# Repository Guidance — PodThai Studio

PodThai Studio (Thai Study / Paper-to-Podcast Generator) converts Thai/English PDF papers,
lecture slides, and study notes into Solo or 2-Host Thai podcasts (`.mp3`) with synced
timestamps, Thai TTS text normalization, and production DevOps observability.

## Architecture & Source Map

- `backend/app/main.py` — FastAPI REST API, SSE event stream (`/api/jobs/{id}/events`), static MP3/script downloads, `/health`, `/ready`, `/metrics`.
- `backend/app/services/pdf_extractor.py` — PyMuPDF text extraction + repeated header/footer and page-number stripping.
- `backend/app/services/thai_text_engine.py` — Clean-room open-source Thai PDF artifact repair, Protected-Span detector (stack-based balanced brackets, formulas, numbers, URLs, tech terms), Thai speech normalization, and boundary-safe smart chunker.
- `backend/app/services/script_generator.py` — Solo & 2-Host podcast script generator supporting Gemini REST, OpenAI-compatible REST (BYOK), and Smart Local Extractive fallback.
- `backend/app/services/tts_engine.py` — Pluggable TTS synthesis (`edge` Microsoft Neural Thai voices with concurrency semaphore & retries; `mock` FFmpeg sine generator for deterministic offline CI).
- `backend/app/services/audio_stitcher.py` — FFmpeg audio pipeline (uniform 24kHz WAV normalization, speaker-switch pacing pauses, pure-Python studio intro/outro chimes, EBU R128 `-16 LUFS` mastering to 192kbps MP3, exact turn timestamps via `ffprobe`).
- `backend/app/services/pipeline.py` — End-to-end async job runner and edited-script resynthesis runner with Prometheus instrumentation.
- `backend/app/queue.py` & `backend/app/worker.py` — Dual-mode queue (`local` in-process `asyncio.Queue` for dev; `redis` ARQ pool + standalone worker container for Docker/production).
- `backend/app/database.py` — Async SQLite (WAL mode) job store + in-process SSE event broadcaster.
- `frontend/src/` — React 19 + TypeScript (strict) + Vite + Tailwind CSS v4 studio UI (`PodcastPlayer`, `TranscriptView`, `PipelineStepper`, `PreprocessInspector`, `MetricsPanel`, `LibraryPanel`).
- `samples/demo-thai-ai-paper.pdf` & `scripts/generate_demo_pdf.py` — Reproducible 3-page Thai/English demo PDF (`THSarabunIT9`) for manual upload and extraction verification.
- `docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf`, `.github/workflows/ci.yml` — Multi-container DevOps stack and CI pipeline.

## Essential Invariants (Do Not Break)

1. **PyMuPDF Thai Extraction:** NEVER pass `sort=True` to `page.get_text("text")` in `pdf_extractor.py`. PyMuPDF's `sort=True` drops Thai combining vowels and tone marks due to overlapping/zero-width glyph bounding boxes.
2. **Thai Text Preprocessor Integrity:** Keep `thai_text_engine.py` 100% clean-room open-source. Never split across Protected Spans (balanced brackets, formatted numbers, formulas, versions, currencies) or detach Thai combining marks (`\u0e31`, `\u0e34-\u0e3a`, `\u0e47-\u0e4e`) from their base consonant. Always preserve Thai PDF PUA repair (`\uf700-\uf71a`) and decomposed `ำ` normalization.
3. **BYOK Secret Safety:** `GenerationConfig.llm_api_key` uses `exclude=True`. NEVER persist user-supplied API keys into SQLite `config_json`, logs, script artifacts, or HTTP responses. Never commit `.env` files.
4. **Graceful Degradation:** If a Cloud LLM provider is selected without a key or fails transiently, `script_generator.py` must increment `podcast_llm_fallbacks_total` and fall back cleanly to `local_extractive` instead of failing the job.
5. **Dual-Mode Queue & Offline CI:** Keep `QUEUE_BACKEND=local` working without Redis, `QUEUE_BACKEND=redis` working with `arq app.worker.WorkerSettings`, and `TTS_ENGINE=mock` working offline so CI passes reliably without external network calls.
6. **FFmpeg Concat Portability:** Always write forward-slash absolute paths in FFmpeg concat lists so audio stitching works identically on Windows and Linux containers.

## Verification Commands

Run these after changing code (report which commands were actually run):

```powershell
# Backend lint + tests (requires ffmpeg on PATH)
cd backend
.venv\Scripts\ruff.exe check app tests
.venv\Scripts\pytest.exe -v

# Frontend typecheck + unit tests + production build
cd frontend
npm run typecheck
npm test
npm run build

# Docker Compose syntax check
cd ..
docker compose config -q

# Local dev servers (Backend :8000 + Frontend :5173)
.\scripts\dev.ps1
```

## Related Docs

- [docs/project-context.md](./docs/project-context.md) — Owner background, DevOps 4/2 course goals, 6-point DevOps checklist, and NDA/clean-room guardrails.
- [PRODUCT.md](./PRODUCT.md) — Product requirements, user workflows, constraints, and verification evidence.
- [DESIGN.md](./DESIGN.md) — Visual design system, color/typography tokens, and UI component rules.
- [GLOSSARY.md](./GLOSSARY.md) — Shared Thai NLP, audio, and DevOps terminology.
- [docs/roadmap.md](./docs/roadmap.md) — Phased project roadmap and open decisions.
- [docs/adr/0001-architecture-and-thai-pdf-decisions.md](./docs/adr/0001-architecture-and-thai-pdf-decisions.md) — Key engineering decision records.
