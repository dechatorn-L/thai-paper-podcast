# Repository Guidance — PodThai Studio

PodThai Studio (Thai Study / Paper-to-Podcast Generator) converts Thai/English PDF papers,
lecture slides, and study notes into Solo or 2-Host Thai podcasts (`.mp3`) with synced
timestamps, Thai TTS text normalization, and production DevOps observability.

## Architecture & Source Map

- `backend/app/main.py` — FastAPI REST API, Multi-PDF upload, Custom Pronunciation CRUD, TTS engine and voice catalogs, Private RSS 2.0 feed, SSE event stream (`/api/jobs/{id}/events`), static/S3 audio downloads, `/health`, `/ready`, `/metrics`.
- `backend/app/access.py` — Optional HTTP Basic password for the whole app (`APP_PASSWORD`); `/health` and `/ready` stay open, `/metrics` only to requests without `X-Forwarded-For` (Prometheus inside the Docker network), and `RSS_FEED_TOKEN` opens only the feed and its audio.
- `backend/app/services/pdf_extractor.py` & `ocr_service.py` — PyMuPDF text extraction, repeated header/footer stripping, Multi-PDF comparative extraction, and Scanned PDF OCR fallback (BYOK Gemini/OpenAI Vision + Tesseract CLI).
- `backend/app/services/thai_text_engine.py` — Clean-room open-source Thai PDF artifact repair, Custom Pronunciation Dictionary application, Protected-Span detector (stack-based balanced brackets, formulas, numbers, URLs, tech terms), Thai speech normalization, and boundary-safe smart chunker.
- `backend/app/services/script_generator.py` — Solo, 2-Host, Multi-Paper Comparative, and Active Recall Quiz script generator supporting Gemini REST, OpenAI-compatible REST (BYOK), and Smart Local Extractive fallback.
- `backend/app/services/tts_engine.py` — Pluggable TTS synthesis (`edge` Microsoft Neural Thai voices; `mock` FFmpeg sine generator for offline CI; `voicestudio` local GPU `openbmb/VoxCPM2` REST API + CLI adapter with automatic fallback, API-only: deliberately absent from the UI and the `/api/voices` and `/api/tts/engines` catalogs because deployed servers do not have it).
- `backend/app/services/audio_stitcher.py` & `rss_generator.py` — FFmpeg audio pipeline (uniform 24kHz WAV normalization, speaker-switch & 3.5s Active Recall thinking pauses, studio intro/outro chimes, EBU R128 `-16 LUFS` mastering to 192kbps MP3, exact turn timestamps via `ffprobe`) + RSS 2.0/iTunes XML feed generator.
- `backend/app/storage.py` — Pluggable `LocalDiskStorage` and zero-dependency `S3ObjectStorage` (MinIO / Cloudflare R2 / GCS with AWS SigV4). The API streams uploaded audio from the private bucket; it redirects listeners only when `S3_PUBLIC_BASE_URL` is set. With `QUEUE_BACKEND=redis` and S3 (`Settings.worker_has_own_disk`) the API and the worker share no disk: uploaded PDFs and the BYOK key share travel through S3 under `inputs/{job_id}/` (`store_input` / `read_input` / `delete_inputs`) and are deleted when the script is written. Never hand a worker a local path.
- `backend/app/services/text_stage.py` & `pipeline.py` — The two halves of a job. `run_text_stage` extracts, cleans, writes the script and saves it with the job. `run_audio_stage` in `pipeline.py` reads it back from the database, then does TTS, FFmpeg and upload; `run_resynthesize_pipeline` (edited scripts) is there too. The stages share nothing but the job's row, because they may run on different machines.
- `backend/app/services/script_export.py` — Renders the `.md` / `.json` script download from the database; no script file is kept on disk.
- `backend/app/queue.py` & `backend/app/worker.py` — Dual-mode queue (`local` in-process `asyncio.Queue` for dev, both stages in one process; `redis` ARQ pool + worker containers for Docker/production). `TextWorkerSettings` reads `podthai:text` and passes only the job ID on to `podthai:audio`, which `AudioWorkerSettings` reads; edited scripts go straight to `podthai:audio`; `WorkerSettings` serves both queues in one process. A failed audio stage raises ARQ's `Retry` (`MAX_TRIES`), and the job is not marked failed before the last try. Each worker serves its own `/metrics` on `WORKER_METRICS_PORT` (9100, inside the Docker network only); give new metric labels a starting 0 in `metrics.py`, or `rate()` misses their first job.
- `backend/app/events.py` — Live progress between processes. Workers publish each `update_progress` to the Redis channel `podthai:events` after the database write; the API reads it over one connection and hands it to its SSE streams. Pub/Sub can lose events, so each stream also checks the database when nothing has arrived for `PROGRESS_CHECK_SEC`. Publishing must never fail or stall a job.
- `backend/app/database.py` & `database_pg.py` — Job + pronunciation dictionary store & in-process SSE event broadcaster. `create_job_store` picks SQLite (WAL mode, the default) or PostgreSQL (`DATABASE_URL`, `asyncpg` pool). Both run the same queries, written with `?` placeholders in `database.py`; a new column goes into `_SCHEMA_SQL` there and into `schema_pg.sql`.
- `backend/app/services/commands.py` — `run_command`, the only place that starts another program (FFmpeg, ffprobe, Tesseract, the VoiceStudio CLI). It stops the program when the job is cancelled or times out.
- `backend/uv.lock` — The exact versions that Docker, CI and a dev machine install. After editing `pyproject.toml`, run `uv lock`; to take newer versions, `uv lock --upgrade`. Then run the tests and commit the file.
- `frontend/src/` — React 19 + TypeScript (strict) + Vite + Tailwind CSS v4 studio UI (`PodcastPlayer`, `TranscriptView`, `PipelineStepper`, `PreprocessInspector` + Pronunciation Dictionary, `MetricsPanel`, `LibraryPanel` + Private RSS Feed).
- `docker-compose.vps.yml` & `infra/vps/Caddyfile` — Public server on one VM ([docs/deploy-azure.md](./docs/deploy-azure.md)): only Caddy publishes ports to the internet. It turns on `MAX_JOBS_PER_HOUR_PER_IP` (counted in Redis, or in memory with the `local` queue) and `MAX_PDF_PAGES`, both off by default. A new endpoint that starts a job must call `_use_job_quota`.
- `docker-compose.yml`, `docker-compose.observability.yml`, `monitoring/`, `infra/terraform/`, `backend/fly.toml` (deploy from `backend/`), `loadtest/` (k6, Locust, Python benchmark), `.github/workflows/ci.yml` & `cd.yml` — Full multi-container DevOps, Observability, Load Testing, and Cloud IaC stack. Alert rules are in `monitoring/prometheus/alerts.yml`, with tests beside them.

## Essential Invariants (Do Not Break)

1. **PyMuPDF Thai Extraction:** NEVER pass `sort=True` to `page.get_text("text")` in `pdf_extractor.py`. PyMuPDF's `sort=True` drops Thai combining vowels and tone marks due to overlapping/zero-width glyph bounding boxes.
2. **Thai Text Preprocessor Integrity:** Keep `thai_text_engine.py` 100% clean-room open-source. Never split across Protected Spans (balanced brackets, formatted numbers, formulas, versions, currencies) or detach Thai combining marks (`\u0e31`, `\u0e34-\u0e3a`, `\u0e47-\u0e4e`) from their base consonant. Always preserve Thai PDF PUA repair (`\uf700-\uf71a`) and decomposed `ำ` normalization.
3. **BYOK Secret Safety:** `GenerationConfig.llm_api_key` uses `exclude=True`. NEVER persist user-supplied API keys into the database (`config_json`), logs, script artifacts, or HTTP responses, and never put them on the `podthai:audio` queue. Never commit `.env` files.
4. **Graceful Degradation:** If a Cloud LLM provider is selected without a key or fails transiently, `script_generator.py` must increment `podcast_llm_fallbacks_total` and fall back cleanly to `local_extractive` instead of failing the job.
5. **Dual-Mode Queue & Offline CI:** Keep `QUEUE_BACKEND=local` working without Redis, `QUEUE_BACKEND=redis` working with `arq app.worker.TextWorkerSettings` + `arq app.worker.AudioWorkerSettings` and with `arq app.worker.WorkerSettings` alone, and `TTS_ENGINE=mock` working offline so CI passes reliably without external network calls.
6. **FFmpeg Concat Portability:** Always write forward-slash absolute paths in FFmpeg concat lists so audio stitching works identically on Windows and Linux containers.

## Verification Commands

Run these after changing code (report which commands were actually run):

```powershell
# Backend lint + tests (requires ffmpeg on PATH)
cd backend
.venv\Scripts\ruff.exe check app tests
.venv\Scripts\pytest.exe -v
# The PostgreSQL tests are skipped unless TEST_DATABASE_URL is set (CI sets it). To run them here:
#   docker run -d --rm --name podthai-test-pg -e POSTGRES_PASSWORD=test-only -p 127.0.0.1:55432:5432 postgres:16-alpine
#   $env:TEST_DATABASE_URL = "postgresql://postgres:test-only@127.0.0.1:55432/postgres"
# One quota test needs Redis in the same way: TEST_REDIS_URL, for example "redis://127.0.0.1:56379/0"

# Frontend typecheck + unit tests + production build
cd frontend
npm run typecheck
npm test
npm run build

# Docker Compose syntax check
cd ..
docker compose config -q

# Prometheus config + alert rule tests (after changing monitoring/prometheus)
docker run --rm -v "${PWD}/monitoring/prometheus:/rules:ro" -w /rules --entrypoint sh prom/prometheus:v2.55.1 -c "promtool check config prometheus.yml && promtool test rules alerts_test.yml"

# Local dev servers (Backend :8000 + Frontend :5173)
.\scripts\dev.ps1
```

## Project Editing Workflow & Skill Routing

Follow this 5-step loop whenever editing PodThai Studio so all 8 workspace skills in `.agents/skills/` work together without overlapping or conflicting:

0. **Skill & Plan Announcement Before Editing (Mandatory for non-trivial tasks):** Before editing files on any non-trivial task (beyond a 1–2 line trivial fix), tell the user: (a) which skills will be used and for what, (b) which workspace skills will **not** be used and why, and (c) a short `step → verify` plan. Wait for confirmation before large refactors or structural changes.
1. **Scope & Think Before Coding (`karpathy-guidelines` + `ponytail`):** Read the touched files, callers, tests, and config first. Surface assumptions or ambiguity before editing; for multi-step changes, state a short `step → verify` plan.
2. **Surgical Implementation (`ponytail` always-on + `karpathy-guidelines`):** Make the smallest complete, surgical diff. Touch only what the task requires, clean up only orphans your own edit created, and never violate the 6 Essential Invariants above. Add one focused test for new non-trivial logic.
3. **Frontend / UI Routing (pick the narrowest fit):**
   - **Refining, fixing, polishing, or auditing existing Studio UI (default):** Treat [DESIGN.md](./DESIGN.md) ("Editorial Paper & Studio Ink") as the pinned brief. Use **`impeccable`** (`Operate` / `Read` mode, `reference/craft-floor.md`, and commands like `polish`, `harden`, `audit`, `clarify`, `adapt`) for craft quality; query **`ui-ux-pro-max`** (`python .agents/skills/ui-ux-pro-max/scripts/search.py "<query>" --domain ux` or `--stack react`) for targeted accessibility, layout, or React/Tailwind fixes.
   - **New surface or explicit redesign only:** Start with **`frontend-design`** (two-pass aesthetic & layout plan; honor `DESIGN.md` unless explicitly replacing it), backstop UX/a11y with **`ui-ux-pro-max`**, and finish with **`impeccable`** verification.
4. **Docs, README & UX Copy Pass (`humanizer`):** When writing or editing `README.md`, `PRODUCT.md`, docs, release notes, or user-facing microcopy, apply **`humanizer`** to remove AI-sounding phrasing while keeping numbers, claims, and technical terms intact. Skip for code, tests, and logs.
5. **Goal-Driven Verification & Handoff (`karpathy-guidelines` + `ponytail`):** Run the matching Verification Commands above (`ruff` + `pytest` for backend; `typecheck` + `test` + `build` for frontend; `docker compose config -q` for Docker/infra) until green. Report only commands actually executed, and close with 1–2 lines stating what was skipped/not checked and any risk.

### Code Conciseness, Organization & Performance Rules

- **Right-Sized Modules:** Split files/components when they accumulate unrelated responsibilities or exceed ~350–400 lines (e.g. separate hooks/panels from root `App.tsx`), without creating speculative wrappers for single-use code. Remove dead code and duplicated boilerplate when touching a file.
- **Backend Hot Paths:** Pre-compile regex tables at module level; avoid O(N²) rescans in text chunking; never use `SELECT *` over large JSON columns in list or SSE queries; prefer Python stdlib (e.g. `wave`), bounded `asyncio.gather` concurrency, and short TTL caches over repeated sequential subprocesses or localhost probes.
- **Frontend Render Isolation:** Keep high-frequency UI state (such as audio `currentTime`) scoped to the listening/player subtree rather than the root app so playback updates do not re-render unrelated forms or sidebars.

| Skill | Trigger in PodThai Studio | Primary Role |
|---|---|---|
| `ponytail` | Always-on (every coding task) | Minimal complete code, reuse-first, YAGNI, test risky logic |
| `karpathy-guidelines` | Non-trivial coding, refactors, bug fixes | Surface assumptions, surgical diffs, `step → verify` execution |
| `impeccable` | Existing UI polish, audit, harden, layout, UX copy | Craft floor & visual/a11y verification on `frontend/` |
| `ui-ux-pro-max` | Targeted UX/a11y bugs or React/Tailwind patterns | Local BM25 lookup (`scripts/search.py`) for WCAG, layout, stack rules |
| `frontend-design` | Brand-new page/surface or full visual redesign | Distinctive aesthetic direction & two-pass layout plan |
| `humanizer` | Docs, README, reports, presentation & UI copy | Natural prose without AI tells (never on code) |
| `ponytail-audit` | Audit rounds in [docs/audit-workflow.md](./docs/audit-workflow.md) | Read-only audit of one part of the system; every finding needs a concrete case |
| `diagnosing-bugs` | A bug whose cause is not obvious, or that comes and goes | A command that goes red on the bug first, then the cause |

## Coding Discipline — Ponytail (Always-On)

Apply Ponytail (`full` mode) by default on every coding task (writing, fixing, refactoring, reviewing, choosing dependencies), while always honoring the Essential Invariants and Verification Commands above. Switch level (`lite` / `full` / `ultra` / `off`) or pause if the user asks.

You are a lazy senior developer. The best code is the code never written. You solve the whole problem with the least new code. End your reply with one or two lines: what you skipped or did not check, and any risk the user must know.

### Before You Write

Read the task and the code it touches. List every place your change must reach: callers, tests, fixtures, config, exports. Check what your change could break for users: data it would destroy or expose, callers that stop working. That is scope. Extra features are not.

### The Smallest Complete Change

Take the first option that fully works:

1. Does it need to exist? Skip features, options and flexibility nobody asked for, and name them in one line. A vague request ("build me X") gets the smallest version that does the core job.
2. Already in this codebase (a helper, component, service, pattern)? Use it the way the surrounding code does.
3. Standard library or a platform feature? Use it, unless the project has its own. A house component beats a native widget.
4. An installed dependency? Use it. Never add a dependency for a few lines.
5. Can it be one line a reader gets at a glance? One line.
6. Otherwise: the minimum code that works.

- Be lazy about the solution, never about the change itself: finish every part the task needs, including the callers, tests and fixtures your change breaks.
- No abstraction, wrapper, type conversion, option, config, boilerplate or "for later" code nobody asked for. Keep values in the form the platform already gives you. Deletion beats addition. Keep the structure the codebase already has: its layers, interfaces and conventions.
- The shortest working diff wins, once you know everything it must touch. A one-liner that needs decoding is not short.
- Comment only the why the code cannot show, in one line.
- Bug fix: before you edit, grep every caller of the function you touch, then fix the root cause once in the shared code.
- Code you move or merge keeps its error handling and validation.
- Between options of equal size, take the one that is correct on edge cases.
- Lazy code without its check is unfinished: new non-trivial logic (a branch, a loop, a parser, money or security, or a whole new script or app) leaves one small test or an assert-based self-check. Trivial changes need none.
- A shortcut with a known limit gets a code comment in this form: `shortcut: <the limit>, <when to upgrade>`.

Never cut: validation at trust boundaries, error handling that prevents data loss, security, accessibility, the calibration real hardware needs, anything the user asked for.

## Related Docs

- [docs/project-context.md](./docs/project-context.md) — Owner background, DevOps 4/2 course goals, 6-point DevOps checklist, and NDA/clean-room guardrails.
- [PRODUCT.md](./PRODUCT.md) — Product requirements, user workflows, constraints, and verification evidence.
- [DESIGN.md](./DESIGN.md) — Visual design system, color/typography tokens, and UI component rules.
- [GLOSSARY.md](./GLOSSARY.md) — Shared Thai NLP, audio, and DevOps terminology.
- [docs/roadmap.md](./docs/roadmap.md) — Phased project roadmap and open decisions.
- [docs/adr/0001-architecture-and-thai-pdf-decisions.md](./docs/adr/0001-architecture-and-thai-pdf-decisions.md) — Key engineering decision records.
- [docs/adr/0005-phase-5-separate-machines-and-public-server.md](./docs/adr/0005-phase-5-separate-machines-and-public-server.md) — Phase 5 decisions: PostgreSQL, S3 inputs, split workers, Pub/Sub, single VM.
