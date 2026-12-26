"""End-to-end podcast generation pipeline: Extract/OCR -> Clean/Pronunciation -> Script/Recall -> TTS -> FFmpeg -> Storage."""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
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
from app.services.pdf_extractor import (
    extract_multiple_pdfs_async,
    extract_text_from_pdf_async,
)
from app.services.script_generator import generate_podcast_script
from app.services.thai_text_engine import chunk_text_smart
from app.services.tts_engine import synthesize_chunk
from app.storage import create_storage

logger = logging.getLogger(__name__)


def _format_timestamp(sec: float | None) -> str:
    if sec is None:
        return "00:00"
    mins, secs = divmod(max(0, int(round(sec))), 60)
    return f"{mins:02d}:{secs:02d}"


def _write_script_artifacts(job_dir: Path, title: str, turns: list[ScriptTurn]) -> None:
    kind_badges = {
        "recall_question": " [Active Recall Q]",
        "recall_answer": " [Active Recall A]",
    }
    md_lines = [f"# {title}", ""]
    for turn in turns:
        ts = f"[{_format_timestamp(turn.start_sec)} - {_format_timestamp(turn.end_sec)}]"
        badge = kind_badges.get(turn.turn_kind, "")
        md_lines.extend(
            [f"### {ts} {turn.speaker_name}{badge} (`{turn.voice}`)", turn.raw_text, ""]
        )
    (job_dir / "script.md").write_text("\n".join(md_lines), encoding="utf-8")
    (job_dir / "script.json").write_text(
        json.dumps(
            {"title": title, "turns": [t.model_dump() for t in turns]},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def _record_stage(stages: list[StageTiming], stage: str, started: float) -> None:
    elapsed = time.perf_counter() - started
    STAGE_LATENCY_SECONDS.labels(stage=stage).observe(elapsed)
    stages.append(StageTiming(stage=stage, duration_ms=round(elapsed * 1000, 1)))


@asynccontextmanager
async def _pipeline_guard(
    job_id: str, store: JobStore, job_dir: Path, fail_message: str
) -> AsyncIterator[None]:
    ACTIVE_JOBS.inc()
    try:
        yield
    except Exception as exc:
        logger.exception("%s (job_id=%s)", fail_message, job_id)
        JOBS_COMPLETED.labels(status="failed").inc()
        await store.update_progress(
            job_id,
            status=JobStatus.FAILED,
            progress=100,
            stage_message=fail_message,
            error=str(exc),
        )
    finally:
        ACTIVE_JOBS.dec()
        for temp_dir in ("tts_chunks", "work"):
            shutil.rmtree(job_dir / temp_dir, ignore_errors=True)


async def _synthesize_and_stitch(
    *,
    job_id: str,
    title: str,
    turns: list[ScriptTurn],
    speaking_rate: float,
    add_intro_outro: bool,
    requested_tts_engine: str,
    job_dir: Path,
    store: JobStore,
    settings: Settings,
    stages: list[StageTiming],
    base_metrics: dict[str, object],
    started_at: float,
) -> None:
    chunks_dir = job_dir / "tts_chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)

    synth_items: list[tuple[str, ScriptTurn, Path]] = []
    turn_chunk_files: list[list[Path]] = []
    for t_idx, turn in enumerate(turns):
        files_for_turn: list[Path] = []
        for c_idx, chunk_text in enumerate(turn.chunks or [turn.tts_text]):
            if not chunk_text.strip():
                continue
            out_file = chunks_dir / f"turn_{t_idx:03d}_chunk_{c_idx:03d}.mp3"
            files_for_turn.append(out_file)
            synth_items.append((chunk_text, turn, out_file))
        turn_chunk_files.append(files_for_turn)

    total_chunks = len(synth_items)
    if total_chunks == 0:
        raise ValueError("สคริปต์ไม่มีข้อความสำหรับสังเคราะห์เสียง")

    t_synth = time.perf_counter()
    await store.update_progress(
        job_id,
        status=JobStatus.SYNTHESIZING,
        progress=45,
        stage_message=f"กำลังสังเคราะห์เสียงด้วย {requested_tts_engine.upper()} (0/{total_chunks} ชิ้นส่วน)...",
        script_turns=turns,
    )

    # Local GPU VoiceStudio runs sequentially (semaphore=1) to avoid CUDA OOM on consumer GPUs
    concurrency = 1 if requested_tts_engine == "voicestudio" else max(1, settings.tts_concurrency)
    semaphore = asyncio.Semaphore(concurrency)
    completed_count = 0
    progress_lock = asyncio.Lock()
    engines_used: set[str] = set()
    tts_fallback_triggered = False

    async def _worker(text: str, turn: ScriptTurn, out_file: Path) -> None:
        nonlocal completed_count, tts_fallback_triggered
        outcome = await synthesize_chunk(
            text=text,
            voice=turn.voice,
            speaking_rate=speaking_rate,
            output_path=out_file,
            engine=requested_tts_engine,
            settings=settings,
            semaphore=semaphore,
            host_edge_voice=(
                settings.default_host_b_voice
                if turn.speaker_id == "host_b"
                else settings.default_host_a_voice
            ),
        )
        async with progress_lock:
            engines_used.add(outcome.engine_used)
            tts_fallback_triggered = tts_fallback_triggered or outcome.fallback_triggered
            completed_count += 1
            pct = 45 + int((completed_count / total_chunks) * 38)
            await store.update_progress(
                job_id,
                status=JobStatus.SYNTHESIZING,
                progress=pct,
                stage_message=(
                    f"กำลังสังเคราะห์เสียง {outcome.engine_used.upper()} "
                    f"({completed_count}/{total_chunks} ชิ้นส่วน)..."
                ),
            )

    tasks = [asyncio.create_task(_worker(*item)) for item in synth_items]
    try:
        await asyncio.gather(*tasks)
    finally:
        # gather() leaves the other chunks running after one fails; they would set a failed job back
        # to "synthesizing" and recreate the working folder.
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    _record_stage(stages, "synthesizing", t_synth)

    t_stitch = time.perf_counter()
    await store.update_progress(
        job_id,
        status=JobStatus.STITCHING,
        progress=88,
        stage_message="กำลังรวมเสียง ปรับความดังระดับพอดแคสต์ (-16 LUFS) ด้วย FFmpeg...",
    )

    stitch_res = await stitch_podcast_audio(
        turns=turns,
        turn_chunk_files=turn_chunk_files,
        work_dir=job_dir / "work",
        output_mp3=job_dir / "podcast.mp3",
        add_intro_outro=add_intro_outro,
    )
    _record_stage(stages, "stitching", t_stitch)

    _write_script_artifacts(job_dir, title, stitch_res.timed_turns)
    stored_ref = await create_storage(settings).store_audio(job_id, stitch_res.output_path)

    total_sec = round(time.perf_counter() - started_at, 2)
    rtf = round(total_sec / max(0.1, stitch_res.duration_sec), 3)
    AUDIO_RTF.observe(rtf)

    effective_tts = (
        ",".join(sorted(engines_used)) if engines_used else requested_tts_engine
    )
    metrics = PipelineMetrics(
        total_duration_sec=total_sec,
        audio_duration_sec=stitch_res.duration_sec,
        real_time_factor=rtf,
        total_chunks=total_chunks,
        total_turns=len(stitch_res.timed_turns),
        llm_used=str(base_metrics.get("llm_used", "resynth")),
        llm_fallback_triggered=bool(base_metrics.get("llm_fallback_triggered", False)),
        tts_engine_used=effective_tts,
        tts_fallback_triggered=tts_fallback_triggered,
        ocr_pages_count=int(base_metrics.get("ocr_pages_count", 0)),
        source_documents_count=int(base_metrics.get("source_documents_count", 1)),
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
        audio_path=stored_ref,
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
    pdf_paths: list[tuple[str, Path]] | None = None,
) -> None:
    """Run the full document -> OCR -> Thai preprocess -> script -> TTS -> FFmpeg pipeline."""
    started_at = time.perf_counter()
    stages: list[StageTiming] = []
    job_dir = settings.jobs_dir / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    async with _pipeline_guard(job_id, store, job_dir, "เกิดข้อผิดพลาดระหว่างสร้างพอดแคสต์"):
        merged_pronunciations = {
            **(await store.get_pronunciation_dict()),
            **config.custom_pronunciations,
        }
        effective_config = config.model_copy(update={"custom_pronunciations": merged_pronunciations})

        # 1. Extract text (Single PDF with OCR fallback, Multi-PDF, or pasted text)
        t_extract = time.perf_counter()
        source_pages, ocr_pages_count, source_documents_count = 1, 0, 1
        title_hint: str | None = None
        document_names: list[str] | None = None

        if source_type == "multi_pdf":
            if not pdf_paths:
                raise FileNotFoundError("ไม่พบไฟล์ PDF สำหรับโหมด Multi-PDF Synthesis")
            await store.update_progress(
                job_id,
                status=JobStatus.EXTRACTING,
                progress=8,
                stage_message=f"กำลังดึงข้อความจากเอกสาร {len(pdf_paths)} ฉบับด้วย PyMuPDF + OCR Fallback...",
            )
            extracted = await extract_multiple_pdfs_async(
                pdf_paths, config=effective_config, settings=settings, max_chars=settings.max_input_chars
            )
            text_content = extracted.text
            source_pages, ocr_pages_count = extracted.page_count, extracted.ocr_pages_count
            source_documents_count, title_hint = extracted.documents_count, extracted.title_hint
            document_names = [name for name, _ in pdf_paths]
        elif source_type == "pdf":
            if pdf_path is None or not pdf_path.exists():
                raise FileNotFoundError("ไม่พบไฟล์ PDF ต้นฉบับสำหรับประมวลผล")
            await store.update_progress(
                job_id,
                status=JobStatus.EXTRACTING,
                progress=8,
                stage_message="กำลังดึงข้อความภาษาไทย/อังกฤษจากไฟล์ PDF ด้วย PyMuPDF (รองรับ OCR Fallback)...",
            )
            pdf_bytes = await asyncio.to_thread(pdf_path.read_bytes)
            extracted = await extract_text_from_pdf_async(
                pdf_bytes, config=effective_config, settings=settings, max_chars=settings.max_input_chars
            )
            text_content = extracted.text
            source_pages, ocr_pages_count, title_hint = (
                extracted.page_count,
                extracted.ocr_pages_count,
                extracted.title_hint,
            )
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

        _record_stage(stages, "extracting", t_extract)

        # 2. Thai Clean + Custom Pronunciations + Protected-Span Smart Chunking
        t_clean = time.perf_counter()
        ocr_note = f" (OCR {ocr_pages_count} หน้า)" if ocr_pages_count > 0 else ""
        await store.update_progress(
            job_id,
            status=JobStatus.CLEANING,
            progress=20,
            stage_message=f"กำลังทำความสะอาดข้อความ{ocr_note} ใช้พจนานุกรมคำอ่าน และแบ่ง Chunk แบบไม่ตัดผ่า...",
            source_excerpt=text_content[:500],
        )
        preprocessed = await asyncio.to_thread(
            chunk_text_smart,
            text_content,
            max_chunk_chars=effective_config.max_chunk_chars,
            strip_citations=effective_config.strip_citations,
            custom_pronunciations=merged_pronunciations,
        )
        _record_stage(stages, "cleaning", t_clean)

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

        # 3. Generate Solo or 2-Host Podcast Script (+ optional Multi-Paper & Active Recall)
        t_script = time.perf_counter()
        script_res = await generate_podcast_script(
            preprocessed.cleaned_text,
            config=effective_config,
            source_name=title_hint or source_name,
            settings=settings,
            document_names=document_names,
        )
        _record_stage(stages, "scripting", t_script)

        # 4 & 5. TTS Synthesis + FFmpeg Mastering
        await _synthesize_and_stitch(
            job_id=job_id,
            title=script_res.title,
            turns=script_res.turns,
            speaking_rate=effective_config.speaking_rate,
            add_intro_outro=effective_config.add_intro_outro,
            requested_tts_engine=effective_config.tts_engine or settings.tts_engine,
            job_dir=job_dir,
            store=store,
            settings=settings,
            stages=stages,
            base_metrics={
                "llm_used": script_res.provider_used,
                "llm_fallback_triggered": script_res.fallback_triggered,
                "ocr_pages_count": ocr_pages_count,
                "source_documents_count": source_documents_count,
                "source_pages": source_pages,
                "source_chars": len(text_content),
            },
            started_at=started_at,
        )


async def run_resynthesize_pipeline(
    *,
    job_id: str,
    title: str,
    turns: list[ScriptTurn],
    speaking_rate: float,
    add_intro_outro: bool,
    store: JobStore,
    settings: Settings,
    tts_engine: str | None = None,
    custom_pronunciations: dict[str, str] | None = None,
) -> None:
    """Re-normalize edited turns and re-synthesize audio cleanly."""
    started_at = time.perf_counter()
    stages: list[StageTiming] = []
    job_dir = settings.jobs_dir / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    async with _pipeline_guard(job_id, store, job_dir, "เกิดข้อผิดพลาดระหว่างสังเคราะห์เสียงใหม่"):
        merged_pronunciations = {
            **(await store.get_pronunciation_dict()),
            **(custom_pronunciations or {}),
        }

        t_clean = time.perf_counter()
        normalized_turns: list[ScriptTurn] = []
        for idx, turn in enumerate(turns):
            processed = chunk_text_smart(
                turn.raw_text,
                max_chunk_chars=settings.max_chunk_chars,
                custom_pronunciations=merged_pronunciations,
            )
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
        stages.append(StageTiming(stage="cleaning", duration_ms=round((time.perf_counter() - t_clean) * 1000, 1)))

        await _synthesize_and_stitch(
            job_id=job_id,
            title=title,
            turns=normalized_turns,
            speaking_rate=speaking_rate,
            add_intro_outro=add_intro_outro,
            requested_tts_engine=tts_engine or settings.tts_engine,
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
