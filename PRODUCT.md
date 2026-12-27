# PodThai Studio — Product Specification

<!-- product-schema 1 -->

## Platform

Web application (Desktop-first Studio layout with responsive mobile/tablet support) backed by a containerized Python REST/SSE API and asynchronous text and audio workers.

## Users

- **University students & researchers in Thailand** who have dense Thai/English lecture slides, textbooks, or research papers (`.pdf`) and want to listen to clear Thai audio summaries while commuting, walking, or exercising.
- **Technical professionals & AI learners** who read mixed Thai/English documentation containing formulas, benchmarks, version numbers, and technical acronyms that standard TTS systems mispronounce.

## Product Purpose

Convert PDF documents and study notes into natural-sounding Thai **Solo Explainer** or **2-Host Dialogue** podcasts (`.mp3`), solving the core pain point of Thai technical TTS (broken PDF tone marks, split numbers, garbled formulas/brackets, and awkward Thai–English phoneme switching) while exposing transparent text-processing diagnostics and production DevOps observability.

## Operating Context

1. **Zero-Friction Local Use:** Users can launch locally with a single command (`.\scripts\dev.ps1`) and generate real Thai neural podcasts immediately without needing Redis or a paid LLM API key (`QUEUE_BACKEND=local`, `LLM_PROVIDER=local_extractive`, `TTS_ENGINE=edge`).
2. **Optional Enhanced Scripting (BYOK):** Users who want conversational NotebookLM-style rewriting can select Google Gemini or any OpenAI-compatible endpoint (OpenAI, Groq, OpenRouter, Ollama) and supply an ephemeral API key per request. In production, custom endpoints are limited to `LLM_ALLOWED_ORIGINS`.
3. **Production / DevOps Deployment:** The same codebase deploys via `docker compose up --build` with Nginx reverse proxy, FastAPI gateway, Redis + ARQ background workers (one queue for scripts, one for audio, so a failed TTS call is retried without paying for the LLM again), persistent volume storage, health/readiness probes, and Prometheus metrics. Setting `APP_PASSWORD` puts one shared password in front of the whole app; there are no user accounts.

## Core Behavior & Features (All 4 Phases Implemented)

- **Document Ingestion (Single, Multi-PDF & OCR Fallback):**
  - Drag-and-drop single `.pdf` upload or **Multi-PDF comparative synthesis** (`2–5` PDFs via `/api/jobs/multi-pdf`), validated by `.pdf` extension, `%PDF` header, and 20 MB per-file limit, or direct text paste.
  - Automatic stripping of repeated multi-page headers, footers, and page numbers.
  - **Scanned PDF OCR Fallback:** detects image-only pages (< 20 chars) and transcribes them via Vision LLM (BYOK Gemini / OpenAI-compatible) or local Tesseract CLI (`tha+eng`). It reads up to 12 scanned pages per file, and the episode page says how many pages were left out.
- **Thai Text Preprocessing, Custom Dictionary & Live Inspector:**
  - Repairs Thai PDF extraction artifacts (PUA glyphs `\uf700–\uf71a`, decomposed `ำ`, soft hyphens `\u00ad`, stray spaces before combining vowels/tone marks, broken English hyphens, markdown symbols, optional numeric citations `[1, 2]`).
  - Protects balanced brackets, numbers, currencies, percentages, versions, URLs, and mathematical formulas from being sliced across TTS chunks.
  - **Custom Pronunciation Dictionary** (`/api/pronunciations`) persisted in the database and applied automatically across preview, synthesis, and resynthesis.
- **Script Generation & Active Recall Mode:**
  - Supports **2-Host Podcast** (`พี่มิน` + `น้องต้น`), **Solo Explainer**, and **Multi-Paper Comparative** modes across 3 styles (`conversational`, `academic`, `exam_prep`) and 3 lengths (`quick`, `standard`, `deep`).
  - **Active Recall Quiz Mode:** appends 3 review questions with 3.5-second FFmpeg thinking pauses before spoken answers.
  - Automatic graceful fallback to Smart Local Extractive summarization if a Cloud LLM key is omitted or the API fails.
- **Pluggable TTS, Mastering, Synced Playback & Private RSS Feed:**
  - Pluggable TTS engines: **Microsoft Edge Neural TTS** (default hosts `en-US-AvaMultilingualNeural` and `th-TH-NiwatNeural`; `th-TH-PremwadeeNeural` and `en-US-AndrewMultilingualNeural` selectable) and an offline **Mock** engine for CI. The VoiceStudio (`openbmb/VoxCPM2`) adapter is still in the code but is not offered to users, because it needs a GPU PC running that app.
  - FFmpeg mastering (`-16 LUFS`, 192kbps stereo MP3), Studio Intro/Outro chime, per-turn timestamps via `ffprobe`, inline Script Editing & Re-synthesis, and **Private RSS 2.0 + iTunes Feed** (`/api/rss.xml`, `/api/rss/{token}.xml`).
- **Cloud Storage, Observability & IaC:**
  - Pluggable Local / S3-compatible storage (MinIO / Cloudflare R2 / GCS SigV4, streamed through the API so the bucket stays private; with Redis the API and workers need no shared disk), SQLite or PostgreSQL job store (`DATABASE_URL`), Prometheus + Grafana auto-provisioned dashboard (`docker-compose.observability.yml`), Terraform Cloud Run IaC, Fly.io, Caddy HTTPS, and k6/Locust/Python load tests.

## Evidence on Hand

- **Backend Static & Automated Suite (2026-12-27):** `ruff check app tests` (0 errors); `pytest -v` (**144/144 passed**, 7 of them against a real PostgreSQL 16, covering Phase 1–4: Thai NLP regression, PUA/tone-mark repair, Custom Dictionary, PyMuPDF + Vision OCR fallback, VoiceStudio VoxCPM2 HTTP/fallback, S3 SigV4 storage, Multi-PDF comparative synthesis, Active Recall 3.5s pause timing, Private RSS 2.0 token enforcement, SSE streaming, and resynthesis).
- **Frontend Verification (2026-12-27):** `tsc --noEmit` (0 errors), `vitest run` (**17/17 passed**), `vite build` (clean production bundle).
- **Docker Config Check (2026-12-27):** `docker compose config -q` (exit code 0) and `docker compose -f docker-compose.yml -f docker-compose.observability.yml config -q` (exit code 0).
- **Full-Stack Load Test (2026-12-27):** `loadtest/k6-script.js` through nginx on Docker with the mock voice: 25 concurrent users, 3,714 requests, 0 failures, P95 10.57 ms; all 344 submitted episodes finished, at 80 / 151 / 215 per minute with 1 / 2 / 4 `audio-worker` replicas.
- **Concurrent Load Benchmark (2026-12-24):** `loadtest/run_local_benchmark.py` — **146.5 RPS** (`P95 = 155.71 ms`) on `/api/preprocess/preview`; 8 concurrent Duo/Solo + Active Recall jobs produced **278.72s** audio in **18.96s** (**avg RTF = 0.233x**, **14.7 audio-min/wall-min**).
- **Live Edge-TTS E2E Test (2026-12-24):** Uploaded `samples/demo-thai-ai-paper.pdf` -> **111.16s (2.67 MB)** 2-Host Thai MP3 at **RTF = 0.623x**, 13 SSE events.

## Product Principles

1. **Thai Technical Readability First:** Numbers, formulas, brackets, and Thai–English switches must sound natural to human ears, not merely pass string serialization.
2. **Instant Local Gratification, Cloud-Ready Architecture:** Works out of the box with zero paid keys or external infrastructure, yet scales cleanly to Redis/ARQ + Docker + Cloud LLM without rewriting business logic.
3. **Inspectable AI Pipeline:** Show the user *how* text was cleaned, chunked, normalized, scripted, and timed — turning a black-box generator into a trustworthy study and engineering tool.
