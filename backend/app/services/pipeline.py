"""End-to-end podcast generation pipeline: Extract -> Clean/Chunk -> Script -> TTS -> FFmpeg Stitch."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path

from app.config import Settings
from app.database import JobStore
from app.metrics import ACTIVE_JOBS, AUDIO_RTF, JOBS_COMPLETED, STAGE_LATENCY_SECONDS
from app.models import (
    GenerationConfig,
    JobStatus,
    PipelineMetrics,
    ScriptTurn,
    StageTiming,
)
from app.services.audio_stitcher import stitch_podcast_audio
from app.services.pdf_extractor import extract_text_from_pdf_path
from app.services.script_generator import generate_podcast_script
from app.services.thai_text_engine import chunk_text_smart
from app.services.tts_engine import synthesize_chunk

logger = logging.getLogger(__name__)


def _format_timestamp(sec: float | None) -> str:
    if sec is None:
        return "00:00"
    total = max(0, int(round(sec)))
    mins, secs = divmod(total, 60)
    return f"{mins:02d}:{secs:02d}"


def _write_script_artifacts(job_dir: Path, title: str, turns: list[ScriptTurn]) -> None:
    md_lines = [f"# {title}", ""]
    for turn in turns:
        ts = f"[{_format_timestamp(turn.start_sec)} - {_format_timestamp(turn.end_sec)}]"
        md_lines.append(f"### {ts} {turn.speaker_name} (`{turn.voice}`)")
        md_lines.append(turn.raw_text)
        md_lines.append("")
    (job_dir / "script.md").write_text("\n".join(md_lines), encoding="utf-8")
    (job_dir / "script.json").write_text(
        json.dumps(
            {"title": title, "turns": [t.model_dump() for t in turns]},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


async def _synthesize_and_stitch(
    *,
    job_id: str,
    title: str,
    turns: list[ScriptTurn],
    speaking_rate: float,
    add_intro_outro: bool,
    job_dir: Path,
    store: JobStore,
    settings: Settings,
    stages: list[StageTiming],
    base_metrics: dict[str, object],
    started_at: float,
) -> None:
    chunks_dir = job_dir / "tts_chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)

    # Flatten synthesis tasks while preserving per-turn grouping
    synth_items: list[tuple[int, int, str, str, Path]] = []
    turn_chunk_files: list[list[Path]] = []
    for t_idx, turn in enumerate(turns):
        chunk_list = turn.chunks or [turn.tts_text]
        files_for_turn: list[Path] = []
        for c_idx, chunk_text in enumerate(chunk_list):
            if not chunk_text.strip():
                continue
            out_file = chunks_dir / f"turn_{t_idx:03d}_chunk_{c_idx:03d}.mp3"
            files_for_turn.append(out_file)
            synth_items.append((t_idx, c_idx, chunk_text, turn.voice, out_file))
        turn_chunk_files.append(files_for_turn)

    total_chunks = len(synth_items)
    if total_chunks == 0:
        raise ValueError("สคริปต์ไม่มีข้อความสำหรับสังเคราะห์เสียง")

    t_synth = time.perf_counter()
    await store.update_progress(
        job_id,
        status=JobStatus.SYNTHESIZING,
        progress=45,
        stage_message=f"กำลังสังเคราะห์เสียง TTS ({0}/{total_chunks} ชิ้นส่วน)...",
        script_turns=turns,
    )

    semaphore = asyncio.Semaphore(max(1, settings.tts_concurrency))
    completed_count = 0
    progress_lock = asyncio.Lock()

    async def _worker(text: str, voice: str, out_file: Path) -> None:
        nonlocal completed_count
        await synthesize_chunk(
            text=text,
            voice=voice,
            speaking_rate=speaking_rate,
            output_path=out_file,
            engine=settings.tts_engine,
            semaphore=semaphore,
        )
        async with progress_lock:
            completed_count += 1
            pct = 45 + int((completed_count / total_chunks) * 38)
            await store.update_progress(
                job_id,
                status=JobStatus.SYNTHESIZING,
                progress=pct,
                stage_message=f"กำลังสังเคราะห์เสียง TTS ({completed_count}/{total_chunks} ชิ้นส่วน)...",
            )

    await asyncio.gather(*(_worker(txt, v, fp) for _, _, txt, v, fp in synth_items))
    synth_sec = time.perf_counter() - t_synth
    STAGE_LATENCY_SECONDS.labels(stage="synthesizing").observe(synth_sec)
    stages.append(StageTiming(stage="synthesizing", duration_ms=round(synth_sec * 1000, 1)))

    # Stage: FFmpeg audio stitching & loudness mastering
    t_stitch = time.perf_counter()
    await store.update_progress(
        job_id,
        status=JobStatus.STITCHING,
        progress=88,
        stage_message="กำลังรวมเสียง ปรับความดังระดับพอดแคสต์ (-16 LUFS) ด้วย FFmpeg...",
    )

    output_mp3 = job_dir / "podcast.mp3"
    stitch_res = await stitch_podcast_audio(
        turns=turns,
        turn_chunk_files=turn_chunk_files,
        work_dir=job_dir / "work",
        output_mp3=output_mp3,
        add_intro_outro=add_intro_outro,
    )
    stitch_sec = time.perf_counter() - t_stitch
    STAGE_LATENCY_SECONDS.labels(stage="stitching").observe(stitch_sec)
    stages.append(StageTiming(stage="stitching", duration_ms=round(stitch_sec * 1000, 1)))

    _write_script_artifacts(job_dir, title, stitch_res.timed_turns)

    total_sec = round(time.perf_counter() - started_at, 2)
    rtf = round(total_sec / max(0.1, stitch_res.duration_sec), 3)
    AUDIO_RTF.observe(rtf)

    metrics = PipelineMetrics(
        total_duration_sec=total_sec,
        audio_duration_sec=stitch_res.duration_sec,
        real_time_factor=rtf,
        total_chunks=total_chunks,
        total_turns=len(stitch_res.timed_turns),
        llm_used=str(base_metrics.get("llm_used", "resynth")),
        llm_fallback_triggered=bool(base_metrics.get("llm_fallback_triggered", False)),
        tts_engine_used=settings.tts_engine,
        source_pages=int(base_metrics.get("source_pages", 0)),
        source_chars=int(base_metrics.get("source_chars", 0)),
        stages=stages,
    )

    await store.update_progress(
        job_id,
        status=JobStatus.COMPLETED,
        progress=100,
        stage_message="สร้างพอดแคสต์เสร็จสมบูรณ์ พร้อมรับฟังและดาวน์โหลด!",
        title=title,
        script_turns=stitch_res.timed_turns,
        audio_path=str(stitch_res.output_path),
        audio_duration_sec=stitch_res.duration_sec,
        audio_size_bytes=stitch_res.size_bytes,
        metrics=metrics,
    )
    JOBS_COMPLETED.labels(status="completed").inc()


async def run_podcast_pipeline(
    *,
    job_id: str,
    source_type: str,
    source_name: str,
    config: GenerationConfig,
    store: JobStore,
    settings: Settings,
    raw_text: str | None = None,
    pdf_path: Path | None = None,
) -> None:
    """Run the full document -> Thai preprocess -> script -> TTS -> FFmpeg pipeline."""
    ACTIVE_JOBS.inc()
    started_at = time.perf_counter()
    stages: list[StageTiming] = []
    job_dir = settings.jobs_dir / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    try:
        # 1. Extract text (PDF or pasted text)
        t_extract = time.perf_counter()
        source_pages = 1
        title_hint: str | None = None

        if source_type == "pdf":
            if pdf_path is None or not pdf_path.exists():
                raise FileNotFoundError("ไม่พบไฟล์ PDF ต้นฉบับสำหรับประมวลผล")
            await store.update_progress(
                job_id,
                status=JobStatus.EXTRACTING,
                progress=8,
                stage_message="กำลังดึงข้อความภาษาไทย/อังกฤษจากไฟล์ PDF ด้วย PyMuPDF...",
            )
            extracted = await asyncio.to_thread(
                extract_text_from_pdf_path, pdf_path, settings.max_input_chars
            )
            text_content = extracted.text
            source_pages = extracted.page_count
            title_hint = extracted.title_hint
        else:
            await store.update_progress(
                job_id,
                status=JobStatus.EXTRACTING,
                progress=8,
                stage_message="กำลังรับข้อความและตรวจสอบโครงสร้างเอกสาร...",
            )
            text_content = (raw_text or "").strip()
            if not text_content:
                raise ValueError("ข้อความต้นฉบับว่างเปล่า")

        extract_sec = time.perf_counter() - t_extract
        STAGE_LATENCY_SECONDS.labels(stage="extracting").observe(extract_sec)
        stages.append(StageTiming(stage="extracting", duration_ms=round(extract_sec * 1000, 1)))

        # 2. Thai Clean + Protected-Span Smart Chunking
        t_clean = time.perf_counter()
        await store.update_progress(
            job_id,
            status=JobStatus.CLEANING,
            progress=20,
            stage_message="กำลังทำความสะอาด แปลงคำอ่านภาษาไทย และแบ่ง Chunk แบบไม่ตัดผ่าตัวเลข/วงเล็บ...",
            source_excerpt=text_content[:500],
        )
        preprocessed = await asyncio.to_thread(
            chunk_text_smart,
            text_content,
            max_chunk_chars=config.max_chunk_chars,
            strip_citations=config.strip_citations,
        )
        clean_sec = time.perf_counter() - t_clean
        STAGE_LATENCY_SECONDS.labels(stage="cleaning").observe(clean_sec)
        stages.append(StageTiming(stage="cleaning", duration_ms=round(clean_sec * 1000, 1)))

        await store.update_progress(
            job_id,
            status=JobStatus.SCRIPTING,
            progress=32,
            stage_message=(
                f"แบ่งได้ {preprocessed.stats['chunk_count']} ชิ้นส่วน "
                f"(ปกป้อง {preprocessed.stats['protected_spans_count']} spans) — กำลังเขียนสคริปต์พอดแคสต์..."
            ),
            preprocess_summary=preprocessed.stats,
            preprocess_chunks=preprocessed.chunks[:40],
        )

        # 3. Generate Solo or 2-Host Podcast Script
        t_script = time.perf_counter()
        effective_source_name = title_hint or source_name
        script_res = await generate_podcast_script(
            preprocessed.cleaned_text,
            config=config,
            source_name=effective_source_name,
            settings=settings,
        )
        script_sec = time.perf_counter() - t_script
        STAGE_LATENCY_SECONDS.labels(stage="scripting").observe(script_sec)
        stages.append(StageTiming(stage="scripting", duration_ms=round(script_sec * 1000, 1)))

        # 4 & 5. TTS Synthesis + FFmpeg Mastering
        await _synthesize_and_stitch(
            job_id=job_id,
            title=script_res.title,
            turns=script_res.turns,
            speaking_rate=config.speaking_rate,
            add_intro_outro=config.add_intro_outro,
            job_dir=job_dir,
            store=store,
            settings=settings,
            stages=stages,
            base_metrics={
                "llm_used": script_res.provider_used,
                "llm_fallback_triggered": script_res.fallback_triggered,
                "source_pages": source_pages,
                "source_chars": len(text_content),
            },
            started_at=started_at,
        )
    except Exception as exc:
        logger.exception("Podcast pipeline failed for job_id=%s", job_id)
        JOBS_COMPLETED.labels(status="failed").inc()
        await store.update_progress(
            job_id,
            status=JobStatus.FAILED,
            progress=100,
            stage_message="เกิดข้อผิดพลาดระหว่างสร้างพอดแคสต์",
            error=str(exc),
        )
    finally:
        ACTIVE_JOBS.dec()


async def run_resynthesize_pipeline(
    *,
    job_id: str,
    title: str,
    turns: list[ScriptTurn],
    speaking_rate: float,
    add_intro_outro: bool,
    store: JobStore,
    settings: Settings,
) -> None:
    """Re-normalize edited turns and re-synthesize audio cleanly."""
    ACTIVE_JOBS.inc()
    started_at = time.perf_counter()
    stages: list[StageTiming] = []
    job_dir = settings.jobs_dir / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    try:
        t_clean = time.perf_counter()
        normalized_turns: list[ScriptTurn] = []
        for idx, turn in enumerate(turns):
            processed = chunk_text_smart(turn.raw_text, max_chunk_chars=settings.max_chunk_chars)
            chunks = [c.normalized_text for c in processed.chunks if c.normalized_text]
            tts_text = " ".join(chunks) if chunks else turn.raw_text
            normalized_turns.append(
                turn.model_copy(
                    update={
                        "index": idx,
                        "tts_text": tts_text,
                        "chunks": chunks or [tts_text],
                        "start_sec": None,
                        "end_sec": None,
                        "duration_sec": None,
                    }
                )
            )
        clean_sec = time.perf_counter() - t_clean
        stages.append(StageTiming(stage="cleaning", duration_ms=round(clean_sec * 1000, 1)))

        await _synthesize_and_stitch(
            job_id=job_id,
            title=title,
            turns=normalized_turns,
            speaking_rate=speaking_rate,
            add_intro_outro=add_intro_outro,
            job_dir=job_dir,
            store=store,
            settings=settings,
            stages=stages,
            base_metrics={
                "llm_used": "edited_script",
                "llm_fallback_triggered": False,
                "source_pages": 0,
                "source_chars": sum(len(t.raw_text) for t in normalized_turns),
            },
            started_at=started_at,
        )
    except Exception as exc:
        logger.exception("Resynthesize pipeline failed for job_id=%s", job_id)
        JOBS_COMPLETED.labels(status="failed").inc()
        await store.update_progress(
            job_id,
            status=JobStatus.FAILED,
            progress=100,
            stage_message="เกิดข้อผิดพลาดระหว่างสังเคราะห์เสียงใหม่",
            error=str(exc),
        )
    finally:
        ACTIVE_JOBS.dec()
