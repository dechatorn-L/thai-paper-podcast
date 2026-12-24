"""FastAPI application entrypoint for Thai Study / Paper-to-Podcast Generator."""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app import __version__
from app.config import Settings, get_settings
from app.database import JobStore
from app.metrics import JOBS_CREATED
from app.models import (
    CreateTextJobRequest,
    GenerationConfig,
    JobDetail,
    JobStatus,
    JobSummary,
    PreprocessPreviewRequest,
    PreprocessResult,
    ResynthesizeRequest,
    SampleDocument,
    VoiceOption,
)
from app.queue import JobQueueManager
from app.services.audio_stitcher import check_ffmpeg_available
from app.services.samples import SAMPLE_DOCUMENTS, VOICE_OPTIONS
from app.services.thai_text_engine import chunk_text_smart

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    cfg.ensure_dirs()
    store = JobStore(cfg.db_path)
    queue = JobQueueManager(cfg, store)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        await store.init()
        await queue.start()
        app.state.settings = cfg
        app.state.store = store
        app.state.queue = queue
        try:
            yield
        finally:
            await queue.stop()

    app = FastAPI(
        title="Thai Study & Paper-to-Podcast Generator API",
        description=(
            "Convert Thai/English PDF papers and lecture slides into studio-quality Thai "
            "Solo or 2-Host podcasts with protected-span Thai TTS normalization, Edge-TTS, "
            "FFmpeg loudness mastering, SSE progress streaming, and Redis/ARQ job queue."
        ),
        version=__version__,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["Observability"])
    async def health() -> dict[str, object]:
        return {
            "status": "ok",
            "version": __version__,
            "ffmpeg": check_ffmpeg_available(),
            "queue_backend": cfg.queue_backend,
            "tts_engine": cfg.tts_engine,
        }

    @app.get("/ready", tags=["Observability"])
    async def ready() -> dict[str, object]:
        db_ok = await store.ping()
        ffmpeg_ok = check_ffmpeg_available()
        queue_ok = await queue.is_ready()
        if not (db_ok and ffmpeg_ok and queue_ok):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"db": db_ok, "ffmpeg": ffmpeg_ok, "queue": queue_ok},
            )
        return {"ready": True, "db": db_ok, "ffmpeg": ffmpeg_ok, "queue": queue_ok}

    @app.get("/metrics", tags=["Observability"])
    async def metrics() -> PlainTextResponse:
        return PlainTextResponse(generate_latest().decode("utf-8"), media_type=CONTENT_TYPE_LATEST)

    @app.get("/api/voices", response_model=list[VoiceOption], tags=["Catalog"])
    async def list_voices() -> list[VoiceOption]:
        return VOICE_OPTIONS

    @app.get("/api/samples", response_model=list[SampleDocument], tags=["Catalog"])
    async def list_samples() -> list[SampleDocument]:
        return SAMPLE_DOCUMENTS

    @app.post("/api/preprocess/preview", response_model=PreprocessResult, tags=["Thai NLP"])
    async def preview_preprocess(payload: PreprocessPreviewRequest) -> PreprocessResult:
        return chunk_text_smart(
            payload.text,
            max_chunk_chars=payload.max_chunk_chars,
            strip_citations=payload.strip_citations,
        )

    @app.post(
        "/api/jobs/text",
        response_model=JobDetail,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["Podcast Jobs"],
    )
    async def create_text_job(payload: CreateTextJobRequest) -> JobDetail:
        job_id = uuid.uuid4().hex[:12]
        title = (payload.config.title or payload.source_name or "Thai Study Podcast").strip()[:140]
        # model_dump() automatically excludes llm_api_key (exclude=True)
        job = await store.create_job(
            job_id=job_id,
            title=title,
            source_name=payload.source_name,
            source_type="text",
            config_dict=payload.config.model_dump(),
            source_excerpt=payload.text[:500],
        )
        JOBS_CREATED.labels(
            source_type="text",
            mode=payload.config.mode.value,
            llm_provider=payload.config.llm_provider.value,
        ).inc()
        await queue.enqueue_podcast(
            job_id=job_id,
            source_type="text",
            source_name=payload.source_name,
            config=payload.config,
            raw_text=payload.text,
        )
        return job

    @app.post(
        "/api/jobs/pdf",
        response_model=JobDetail,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["Podcast Jobs"],
    )
    async def create_pdf_job(
        file: UploadFile = File(...),
        config_json: str = Form(default="{}"),
    ) -> JobDetail:
        filename = (file.filename or "document.pdf").strip()
        if not filename.lower().endswith(".pdf"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="รองรับเฉพาะไฟล์ .pdf เท่านั้น",
            )

        raw_bytes = await file.read()
        max_bytes = cfg.max_upload_mb * 1024 * 1024
        if len(raw_bytes) > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"ขนาดไฟล์เกินกำหนด ({cfg.max_upload_mb} MB)",
            )
        if not raw_bytes.startswith(b"%PDF"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="ไฟล์ที่อัปโหลดไม่ใช่ไฟล์ PDF ที่ถูกต้อง",
            )

        try:
            gen_config = GenerationConfig.model_validate_json(config_json)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid config_json: {exc}",
            ) from exc

        job_id = uuid.uuid4().hex[:12]
        job_dir = cfg.jobs_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        pdf_path = job_dir / "source.pdf"
        pdf_path.write_bytes(raw_bytes)

        clean_stem = filename.rsplit(".", 1)[0]
        title = (gen_config.title or clean_stem or "PDF Podcast").strip()[:140]
        job = await store.create_job(
            job_id=job_id,
            title=title,
            source_name=filename,
            source_type="pdf",
            config_dict=gen_config.model_dump(),
        )
        JOBS_CREATED.labels(
            source_type="pdf",
            mode=gen_config.mode.value,
            llm_provider=gen_config.llm_provider.value,
        ).inc()
        await queue.enqueue_podcast(
            job_id=job_id,
            source_type="pdf",
            source_name=filename,
            config=gen_config,
            pdf_path=pdf_path,
        )
        return job

    @app.post(
        "/api/jobs/{job_id}/resynthesize",
        response_model=JobDetail,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["Podcast Jobs"],
    )
    async def resynthesize_job(job_id: str, payload: ResynthesizeRequest) -> JobDetail:
        existing = await store.get_job(job_id)
        if not existing:
            raise HTTPException(status_code=404, detail="ไม่พบงานพอดแคสต์ที่ระบุ")

        new_job_id = uuid.uuid4().hex[:12]
        new_title = (payload.title or f"{existing.title} (Edited)").strip()[:140]
        cfg_copy = dict(existing.config)
        cfg_copy["speaking_rate"] = payload.speaking_rate
        cfg_copy["add_intro_outro"] = payload.add_intro_outro

        job = await store.create_job(
            job_id=new_job_id,
            title=new_title,
            source_name=existing.source_name,
            source_type="resynth",
            config_dict=cfg_copy,
            source_excerpt=existing.source_excerpt,
        )
        JOBS_CREATED.labels(
            source_type="resynth",
            mode=str(cfg_copy.get("mode", "duo")),
            llm_provider="edited_script",
        ).inc()
        await queue.enqueue_resynthesize(
            job_id=new_job_id,
            title=new_title,
            turns=payload.turns,
            speaking_rate=payload.speaking_rate,
            add_intro_outro=payload.add_intro_outro,
        )
        return job

    @app.get("/api/jobs", response_model=list[JobSummary], tags=["Podcast Jobs"])
    async def list_jobs(limit: int = Query(default=25, ge=1, le=100)) -> list[JobSummary]:
        return await store.list_jobs(limit=limit)

    @app.get("/api/jobs/{job_id}", response_model=JobDetail, tags=["Podcast Jobs"])
    async def get_job(job_id: str) -> JobDetail:
        job = await store.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="ไม่พบงานพอดแคสต์ที่ระบุ")
        return job

    @app.get("/api/jobs/{job_id}/events", tags=["Podcast Jobs"])
    async def stream_job_events(job_id: str) -> StreamingResponse:
        job = await store.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="ไม่พบงานพอดแคสต์ที่ระบุ")

        async def _event_stream() -> AsyncGenerator[str, None]:
            q = store.subscribe(job_id)
            try:
                last_snapshot: tuple[str, int, str] | None = None
                while True:
                    current = await store.get_job(job_id)
                    if not current:
                        break
                    snap = (current.status.value, current.progress, current.stage_message)
                    if snap != last_snapshot:
                        last_snapshot = snap
                        event_data = {
                            "job_id": current.id,
                            "status": current.status.value,
                            "progress": current.progress,
                            "stage_message": current.stage_message,
                            "error": current.error,
                        }
                        yield f"data: {json.dumps(event_data, ensure_ascii=False)}\n\n"
                    if current.status in (JobStatus.COMPLETED, JobStatus.FAILED):
                        break
                    try:
                        await asyncio.wait_for(q.get(), timeout=0.6)
                    except TimeoutError:
                        # Periodic heartbeat/re-check for cross-process Redis worker updates
                        yield ": keepalive\n\n"
            finally:
                store.unsubscribe(job_id, q)

        return StreamingResponse(
            _event_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/jobs/{job_id}/audio", tags=["Podcast Jobs"])
    async def get_job_audio(job_id: str, download: bool = False) -> FileResponse:
        audio_path = await store.get_audio_path(job_id)
        if not audio_path or not audio_path.exists():
            raise HTTPException(status_code=404, detail="ยังไม่มีไฟล์เสียงสำหรับงานนี้")
        headers = (
            {"Content-Disposition": f'attachment; filename="podcast-{job_id}.mp3"'}
            if download
            else {}
        )
        return FileResponse(path=audio_path, media_type="audio/mpeg", headers=headers)

    @app.get("/api/jobs/{job_id}/script", tags=["Podcast Jobs"])
    async def get_job_script(
        job_id: str,
        fmt: str = Query(default="md", alias="format", pattern="^(md|json)$"),
    ) -> FileResponse:
        job_dir = cfg.jobs_dir / job_id
        target = job_dir / (f"script.{fmt}")
        if not target.exists():
            raise HTTPException(status_code=404, detail="ยังไม่พบไฟล์สคริปต์สำหรับงานนี้")
        media = "text/markdown; charset=utf-8" if fmt == "md" else "application/json"
        return FileResponse(
            path=target,
            media_type=media,
            headers={"Content-Disposition": f'attachment; filename="script-{job_id}.{fmt}"'},
        )

    @app.delete("/api/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["Podcast Jobs"])
    async def delete_job(job_id: str) -> None:
        deleted = await store.delete_job(job_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="ไม่พบงานพอดแคสต์ที่ระบุ")
        job_dir = cfg.jobs_dir / job_id
        if job_dir.exists():
            shutil.rmtree(job_dir, ignore_errors=True)

    return app


app = create_app()
