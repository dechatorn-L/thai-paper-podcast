"""FastAPI application entrypoint for PodThai Studio (Thai Study / Paper-to-Podcast Generator)."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import shutil
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import ValidationError

from app import __version__
from app.access import install_password_gate, same_secret
from app.config import Settings, get_settings
from app.database import create_job_store
from app.metrics import JOBS_CREATED
from app.models import (
    CreatePronunciationRequest,
    CreateTextJobRequest,
    GenerationConfig,
    JobDetail,
    JobStatus,
    JobSummary,
    PreprocessPreviewRequest,
    PreprocessResult,
    PronunciationRule,
    ResynthesizeRequest,
    RssFeedInfo,
    SampleDocument,
    TTSEngineStatus,
    VoiceOption,
)
from app.queue import JobQueueManager
from app.services.audio_stitcher import check_ffmpeg_available
from app.services.pdf_extractor import count_pdf_pages
from app.services.rss_generator import build_podcast_rss_xml
from app.services.samples import SAMPLE_DOCUMENTS, VOICE_OPTIONS
from app.services.script_export import render_script_json, render_script_markdown
from app.services.thai_text_engine import chunk_text_smart
from app.services.tts_engine import list_tts_engines
from app.storage import S3ObjectStorage, StorageUnavailable, create_input_storage

logger = logging.getLogger(__name__)

PROGRESS_CHECK_SEC = 5  # how often an SSE stream looks in the database, in case an event got lost

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)


def _describe_validation_error(exc: RequestValidationError | ValidationError) -> str:
    """List what is wrong without the rejected input, which can hold the user's API key."""
    return "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    cfg.ensure_dirs()
    store = create_job_store(cfg)
    queue = JobQueueManager(cfg, store)
    inputs = create_input_storage(cfg)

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
            await store.close()

    app = FastAPI(
        title="PodThai Studio — Thai Study & Paper-to-Podcast Generator API",
        description=(
            "Convert Thai/English PDF papers (single or multi-PDF, with Vision/Tesseract OCR fallback) "
            "into studio-quality Thai Solo or 2-Host podcasts with protected-span Thai TTS normalization, "
            "custom pronunciation dictionary, Edge-TTS Thai voices, "
            "Active Recall Quiz pauses, FFmpeg -16 LUFS mastering, RSS 2.0 feed, SSE streaming, and Redis/ARQ."
        ),
        version=__version__,
        lifespan=lifespan,
    )

    install_password_gate(app, cfg)  # before CORS, which must stay outermost to answer preflights
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(RequestValidationError)
    async def _on_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": _describe_validation_error(exc)})

    @app.exception_handler(StorageUnavailable)
    async def _on_storage_unavailable(_: Request, exc: StorageUnavailable) -> JSONResponse:
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    def _base_url(request: Request) -> str:
        return (cfg.public_base_url or str(request.base_url)).rstrip("/")

    def _require_allowed_llm_url(config: GenerationConfig) -> None:
        if not cfg.allows_llm_base_url(config.llm_base_url):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"เซิร์ฟเวอร์นี้ใช้ Base URL ได้เฉพาะ {cfg.llm_allowed_origins}",
            )

    def _parse_config_json(config_json: str) -> GenerationConfig:
        try:
            config = GenerationConfig.model_validate_json(config_json)
        except ValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid config_json: {_describe_validation_error(exc)}",
            ) from exc
        _require_allowed_llm_url(config)
        return config

    async def _use_job_quota(request: Request) -> None:
        if not cfg.max_jobs_per_hour_per_ip:
            return
        # Behind a proxy this is the visitor's address only if FORWARDED_ALLOW_IPS names the proxy.
        client = request.client.host if request.client else "unknown"
        jobs, seconds_left = await queue.count_submission(client)
        if jobs > cfg.max_jobs_per_hour_per_ip:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    f"สร้างได้ไม่เกิน {cfg.max_jobs_per_hour_per_ip} ตอนต่อชั่วโมง "
                    f"ลองใหม่ได้ในอีก {math.ceil(seconds_left / 60)} นาที"
                ),
                headers={"Retry-After": str(seconds_left)},
            )

    async def _validate_pdf_bytes(filename: str, raw_bytes: bytes) -> None:
        if not filename.lower().endswith(".pdf"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"รองรับเฉพาะไฟล์ .pdf เท่านั้น ({filename})",
            )
        if len(raw_bytes) > cfg.max_upload_mb * 1024 * 1024:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"ขนาดไฟล์เกินกำหนด ({cfg.max_upload_mb} MB): {filename}",
            )
        if not raw_bytes.startswith(b"%PDF"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"ไฟล์ที่อัปโหลดไม่ใช่ไฟล์ PDF ที่ถูกต้อง ({filename})",
            )
        if not cfg.max_pdf_pages:
            return
        try:
            pages = await asyncio.to_thread(count_pdf_pages, raw_bytes)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=f"เปิดไฟล์ PDF นี้ไม่ได้ ({filename})"
            ) from exc
        if pages > cfg.max_pdf_pages:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"{filename} มี {pages} หน้า รับได้ไม่เกิน {cfg.max_pdf_pages} หน้าต่อไฟล์",
            )

    async def _render_rss_feed(
        request: Request, feed_path: str, supplied_token: str | None
    ) -> Response:
        if cfg.rss_feed_token and not same_secret(supplied_token or "", cfg.rss_feed_token):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid RSS feed token")
        episodes = await store.list_completed_jobs(limit=50)
        xml_text = build_podcast_rss_xml(
            episodes=episodes,
            base_url=_base_url(request),
            feed_path=feed_path,
            audio_token=cfg.rss_feed_token,
        )
        return Response(content=xml_text, media_type="application/rss+xml; charset=utf-8")

    # --- Observability & Catalog ---

    @app.get("/health", tags=["Observability"])
    async def health() -> dict[str, object]:
        return {
            "status": "ok",
            "version": __version__,
            "ffmpeg": check_ffmpeg_available(),
            "queue_backend": cfg.queue_backend,
            "tts_engine": cfg.tts_engine,
            "storage_backend": cfg.storage_backend,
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

    @app.get("/api/tts/engines", response_model=list[TTSEngineStatus], tags=["Catalog"])
    async def get_tts_engines() -> list[TTSEngineStatus]:
        return list_tts_engines()

    @app.get("/api/samples", response_model=list[SampleDocument], tags=["Catalog"])
    async def list_samples() -> list[SampleDocument]:
        return SAMPLE_DOCUMENTS

    # --- Custom Pronunciation Dictionary ---

    @app.get("/api/pronunciations", response_model=list[PronunciationRule], tags=["Thai NLP"])
    async def get_pronunciations() -> list[PronunciationRule]:
        return await store.list_pronunciations()

    @app.post(
        "/api/pronunciations",
        response_model=PronunciationRule,
        status_code=status.HTTP_201_CREATED,
        tags=["Thai NLP"],
    )
    async def create_pronunciation(payload: CreatePronunciationRequest) -> PronunciationRule:
        return await store.upsert_pronunciation(
            term=payload.term, reading=payload.reading, notes=payload.notes
        )

    @app.delete(
        "/api/pronunciations/{rule_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=["Thai NLP"],
    )
    async def delete_pronunciation(rule_id: str) -> None:
        if not await store.delete_pronunciation(rule_id):
            raise HTTPException(status_code=404, detail="ไม่พบคำอ่านในพจนานุกรม")

    @app.post("/api/preprocess/preview", response_model=PreprocessResult, tags=["Thai NLP"])
    async def preview_preprocess(payload: PreprocessPreviewRequest) -> PreprocessResult:
        merged = {**(await store.get_pronunciation_dict()), **payload.custom_pronunciations}
        return chunk_text_smart(
            payload.text,
            max_chunk_chars=payload.max_chunk_chars,
            strip_citations=payload.strip_citations,
            custom_pronunciations=merged,
        )

    # --- Podcast Jobs ---

    @app.post(
        "/api/jobs/text",
        response_model=JobDetail,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["Podcast Jobs"],
    )
    async def create_text_job(request: Request, payload: CreateTextJobRequest) -> JobDetail:
        _require_allowed_llm_url(payload.config)
        await _use_job_quota(request)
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
        request: Request,
        file: UploadFile = File(...),
        config_json: str = Form(default="{}"),
    ) -> JobDetail:
        filename = (file.filename or "document.pdf").strip()
        raw_bytes = await file.read()
        await _validate_pdf_bytes(filename, raw_bytes)
        gen_config = _parse_config_json(config_json)
        await _use_job_quota(request)

        job_id = uuid.uuid4().hex[:12]
        await inputs.store_input(job_id, "source.pdf", raw_bytes)

        title = (gen_config.title or filename.rsplit(".", 1)[0] or "PDF Podcast").strip()[:140]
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
            pdf_path="source.pdf",
        )
        return job

    @app.post(
        "/api/jobs/multi-pdf",
        response_model=JobDetail,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["Podcast Jobs"],
    )
    async def create_multi_pdf_job(
        request: Request,
        files: list[UploadFile] = File(...),
        config_json: str = Form(default="{}"),
    ) -> JobDetail:
        if len(files) < 2:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="โหมด Multi-PDF Synthesis ต้องอัปโหลดอย่างน้อย 2 ไฟล์",
            )
        if len(files) > cfg.max_multi_pdf_files:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"อัปโหลดได้สูงสุด {cfg.max_multi_pdf_files} ไฟล์ต่อตอน",
            )

        gen_config = _parse_config_json(config_json)
        await _use_job_quota(request)
        job_id = uuid.uuid4().hex[:12]

        saved_paths: list[tuple[str, str]] = []
        filenames: list[str] = []
        try:
            for idx, upload in enumerate(files):
                fname = (upload.filename or f"document_{idx + 1}.pdf").strip()
                raw_bytes = await upload.read()
                await _validate_pdf_bytes(fname, raw_bytes)
                stored_name = f"source_{idx + 1}.pdf"
                await inputs.store_input(job_id, stored_name, raw_bytes)
                saved_paths.append((fname, stored_name))
                filenames.append(fname)
        except Exception:
            shutil.rmtree(cfg.jobs_dir / job_id, ignore_errors=True)
            await inputs.delete_inputs(job_id)
            raise

        source_name = " + ".join(filenames)[:180]
        title = (
            gen_config.title
            or f"เปรียบเทียบ {len(filenames)} เอกสาร: "
            + " & ".join(f.rsplit(".", 1)[0] for f in filenames[:2])
        ).strip()[:140]

        job = await store.create_job(
            job_id=job_id,
            title=title,
            source_name=source_name,
            source_type="multi_pdf",
            config_dict=gen_config.model_dump(),
        )
        JOBS_CREATED.labels(
            source_type="multi_pdf",
            mode=gen_config.mode.value,
            llm_provider=gen_config.llm_provider.value,
        ).inc()
        await queue.enqueue_podcast(
            job_id=job_id,
            source_type="multi_pdf",
            source_name=source_name,
            config=gen_config,
            pdf_paths=saved_paths,
        )
        return job

    @app.post(
        "/api/jobs/{job_id}/resynthesize",
        response_model=JobDetail,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["Podcast Jobs"],
    )
    async def resynthesize_job(
        request: Request, job_id: str, payload: ResynthesizeRequest
    ) -> JobDetail:
        existing = await store.get_job(job_id)
        if not existing:
            raise HTTPException(status_code=404, detail="ไม่พบงานพอดแคสต์ที่ระบุ")
        await _use_job_quota(request)

        new_job_id = uuid.uuid4().hex[:12]
        new_title = (payload.title or f"{existing.title} (Edited)").strip()[:140]
        changes = payload.model_dump(
            include={"speaking_rate", "add_intro_outro", "tts_engine"}, exclude_none=True
        )
        config = GenerationConfig.model_validate({**existing.config, **changes})
        config.custom_pronunciations.update(payload.custom_pronunciations)

        job = await store.create_job(
            job_id=new_job_id,
            title=new_title,
            source_name=existing.source_name,
            source_type="resynth",
            config_dict=config.model_dump(),
            source_excerpt=existing.source_excerpt,
        )
        JOBS_CREATED.labels(
            source_type="resynth",
            mode=config.mode.value,
            llm_provider="edited_script",
        ).inc()
        await queue.enqueue_resynthesize(
            job_id=new_job_id,
            title=new_title,
            turns=payload.turns,
            config=config,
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
        if not await store.get_job_progress(job_id):
            raise HTTPException(status_code=404, detail="ไม่พบงานพอดแคสต์ที่ระบุ")

        async def _event_stream() -> AsyncGenerator[str, None]:
            q = store.subscribe(job_id)
            try:
                last_snap: tuple[str, int, str] | None = None
                pending = await store.get_job_progress(job_id)
                while pending is not None:
                    snap = (pending["status"], pending["progress"], pending["stage_message"])
                    if snap != last_snap:
                        last_snap = snap
                        yield f"data: {json.dumps(pending, ensure_ascii=False)}\n\n"
                    if pending["status"] in (JobStatus.COMPLETED.value, JobStatus.FAILED.value):
                        break
                    try:
                        pending = await asyncio.wait_for(q.get(), timeout=PROGRESS_CHECK_SEC)
                    except TimeoutError:
                        yield ": keepalive\n\n"
                        pending = await store.get_job_progress(job_id)
            finally:
                store.unsubscribe(job_id, q)

        return StreamingResponse(
            _event_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/jobs/{job_id}/audio", tags=["Podcast Jobs"])
    async def get_job_audio(job_id: str, request: Request, download: bool = False) -> Response:
        ref = await store.get_audio_ref(job_id)
        if not ref:
            raise HTTPException(status_code=404, detail="ยังไม่มีไฟล์เสียงสำหรับงานนี้")

        headers = (
            {"Content-Disposition": f'attachment; filename="podcast-{job_id}.mp3"'}
            if download
            else {}
        )
        if ref.startswith("s3://"):
            # The file stays on S3 even if STORAGE_BACKEND is switched back to local later.
            storage = S3ObjectStorage(cfg)
            if not download and (public_url := storage.public_url(ref)):
                return RedirectResponse(public_url)
            try:
                return await storage.open_audio(ref, request.headers.get("range"), headers)
            except httpx.HTTPError as exc:
                logger.warning("Could not read audio of job %s from S3: %s", job_id, exc)
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 404:
                    raise HTTPException(
                        status_code=404, detail="ไม่พบไฟล์เสียงของตอนนี้บนที่เก็บไฟล์ (S3)"
                    ) from exc
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="เปิดไฟล์เสียงจากที่เก็บไฟล์ (S3) ไม่ได้ กรุณาลองใหม่ หรือตรวจค่า S3_* ของเซิร์ฟเวอร์",
                ) from exc

        audio_path = Path(ref)
        if not audio_path.exists():
            raise HTTPException(status_code=404, detail="ยังไม่มีไฟล์เสียงสำหรับงานนี้")
        return FileResponse(path=audio_path, media_type="audio/mpeg", headers=headers)

    @app.get("/api/jobs/{job_id}/script", tags=["Podcast Jobs"])
    async def get_job_script(
        job_id: str,
        fmt: str = Query(default="md", alias="format", pattern="^(md|json)$"),
    ) -> Response:
        job = await store.get_job(job_id)
        if not job or job.status != JobStatus.COMPLETED:
            raise HTTPException(status_code=404, detail="ยังไม่พบไฟล์สคริปต์สำหรับงานนี้")
        render = render_script_markdown if fmt == "md" else render_script_json
        return Response(
            render(job.title, job.script_turns),
            media_type="text/markdown; charset=utf-8" if fmt == "md" else "application/json",
            headers={"Content-Disposition": f'attachment; filename="script-{job_id}.{fmt}"'},
        )

    @app.delete("/api/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["Podcast Jobs"])
    async def delete_job(job_id: str) -> None:
        ref = await store.get_audio_ref(job_id)
        if ref and ref.startswith("s3://"):
            try:
                await S3ObjectStorage(cfg).delete_audio(ref)
            except httpx.HTTPError as exc:
                # Keep the job: without it nobody could find or delete the uploaded audio again.
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="ลบไฟล์เสียงบนที่เก็บไฟล์ไม่สำเร็จ จึงยังไม่ได้ลบตอนนี้ กรุณาลองใหม่",
                ) from exc
        await inputs.delete_inputs(job_id)
        if not await store.delete_job(job_id):
            raise HTTPException(status_code=404, detail="ไม่พบงานพอดแคสต์ที่ระบุ")
        job_dir = cfg.jobs_dir / job_id
        if job_dir.exists():
            shutil.rmtree(job_dir, ignore_errors=True)

    # --- Private Podcast RSS 2.0 Feed Export ---

    @app.get("/api/rss/info", response_model=RssFeedInfo, tags=["Distribution"])
    async def get_rss_info(request: Request) -> RssFeedInfo:
        episodes = await store.list_completed_jobs(limit=50)
        # Anyone can call this endpoint, so it shows where the token goes, never the token itself.
        path = "/api/rss/YOUR_TOKEN.xml" if cfg.rss_feed_token else "/api/rss.xml"
        return RssFeedInfo(
            feed_url=f"{_base_url(request)}{path}",
            private_token_enabled=bool(cfg.rss_feed_token),
            episode_count=len(episodes),
        )

    @app.get("/api/rss.xml", tags=["Distribution"])
    async def get_rss_feed(request: Request, token: str | None = None) -> Response:
        return await _render_rss_feed(request, "/api/rss.xml", token)

    @app.get("/api/rss/{feed_token}.xml", tags=["Distribution"])
    async def get_private_rss_feed(feed_token: str, request: Request) -> Response:
        return await _render_rss_feed(request, f"/api/rss/{feed_token}.xml", feed_token)

    return app


app = create_app()
