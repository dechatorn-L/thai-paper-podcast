"""Text half of the pipeline: Extract/OCR -> Clean/Pronunciation -> Script/Recall."""

from __future__ import annotations

import asyncio
import time

from app.config import Settings
from app.database import JobStore
from app.models import GenerationConfig, JobStatus, PipelineMetrics, StageTiming
from app.services.pdf_extractor import (
    extract_multiple_pdfs_async,
    extract_text_from_pdf_async,
)
from app.services.pipeline import FINISHED, SYNTH_START_PCT, pipeline_guard, record_stage
from app.services.script_generator import generate_podcast_script
from app.services.thai_text_engine import chunk_text_smart
from app.storage import create_input_storage


async def run_text_stage(
    *,
    job_id: str,
    source_type: str,
    source_name: str,
    config: GenerationConfig,
    store: JobStore,
    settings: Settings,
    raw_text: str | None = None,
    pdf_path: str | None = None,
    pdf_paths: list[tuple[str, str]] | None = None,
) -> bool:
    """Write the script and save it with the job. True means the audio stage can start.

    pdf_path and pdf_paths hold names of the job's stored inputs; the first item of a pair is the original name.
    """
    job = await store.get_job(job_id)
    if job is None or job.status in FINISHED:
        return False  # deleted while it waited, or the audio stage already ended
    if job.script_turns:
        return True  # an earlier try was stopped after saving the script, so the LLM is not paid twice

    started_at = time.perf_counter()
    stages: list[StageTiming] = []
    inputs = create_input_storage(settings)

    async with pipeline_guard(job_id, store, settings, "เกิดข้อผิดพลาดระหว่างสร้างพอดแคสต์"):
        merged_pronunciations = {
            **(await store.get_pronunciation_dict()),
            **config.custom_pronunciations,
        }
        effective_config = config.model_copy(update={"custom_pronunciations": merged_pronunciations})

        # 1. Extract text (Single PDF with OCR fallback, Multi-PDF, or pasted text)
        t_extract = time.perf_counter()
        source_pages, ocr_pages_count, unread_pages_count, source_documents_count = 1, 0, 0, 1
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
            pdf_items = [(name, await inputs.read_input(job_id, stored)) for name, stored in pdf_paths]
            extracted = await extract_multiple_pdfs_async(
                pdf_items, config=effective_config, settings=settings, max_chars=settings.max_input_chars
            )
            text_content = extracted.text
            source_pages, ocr_pages_count = extracted.page_count, extracted.ocr_pages_count
            unread_pages_count = extracted.unread_pages_count
            source_documents_count, title_hint = extracted.documents_count, extracted.title_hint
            document_names = [name for name, _ in pdf_paths]
        elif source_type == "pdf":
            if pdf_path is None:
                raise FileNotFoundError("ไม่พบไฟล์ PDF ต้นฉบับสำหรับประมวลผล")
            await store.update_progress(
                job_id,
                status=JobStatus.EXTRACTING,
                progress=8,
                stage_message="กำลังดึงข้อความภาษาไทย/อังกฤษจากไฟล์ PDF ด้วย PyMuPDF (รองรับ OCR Fallback)...",
            )
            pdf_bytes = await inputs.read_input(job_id, pdf_path)
            extracted = await extract_text_from_pdf_async(
                pdf_bytes, config=effective_config, settings=settings, max_chars=settings.max_input_chars
            )
            text_content = extracted.text
            source_pages, ocr_pages_count, unread_pages_count, title_hint = (
                extracted.page_count,
                extracted.ocr_pages_count,
                extracted.unread_pages_count,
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

        record_stage(stages, "extracting", t_extract)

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
        record_stage(stages, "cleaning", t_clean)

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
        record_stage(stages, "scripting", t_script)

        # The audio stage may run on another machine, so everything it needs goes into the job's row.
        await store.update_progress(
            job_id,
            status=JobStatus.SYNTHESIZING,
            progress=SYNTH_START_PCT,
            stage_message="เขียนสคริปต์เสร็จแล้ว รอคิวสังเคราะห์เสียง...",
            title=script_res.title,
            script_turns=script_res.turns,
            metrics=PipelineMetrics(
                total_duration_sec=round(time.perf_counter() - started_at, 2),
                llm_used=script_res.provider_used,
                llm_fallback_triggered=script_res.fallback_triggered,
                ocr_pages_count=ocr_pages_count,
                unread_pages_count=unread_pages_count,
                source_documents_count=source_documents_count,
                source_pages=source_pages,
                source_chars=len(text_content),
                stages=stages,
            ),
        )
        return True
    return False
