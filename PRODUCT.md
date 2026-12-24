# PodThai Studio — Product Specification

<!-- product-schema 1 -->

## Platform

Web application (Desktop-first Studio layout with responsive mobile/tablet support) backed by a containerized Python REST/SSE API and asynchronous audio worker.

## Users

- **University students & researchers in Thailand** who have dense Thai/English lecture slides, textbooks, or research papers (`.pdf`) and want to listen to clear Thai audio summaries while commuting, walking, or exercising.
- **Technical professionals & AI learners** who read mixed Thai/English documentation containing formulas, benchmarks, version numbers, and technical acronyms that standard TTS systems mispronounce.

## Product Purpose

Convert PDF documents and study notes into natural-sounding Thai **Solo Explainer** or **2-Host Dialogue** podcasts (`.mp3`), solving the core pain point of Thai technical TTS (broken PDF tone marks, split numbers, garbled formulas/brackets, and awkward Thai–English phoneme switching) while exposing transparent text-processing diagnostics and production DevOps observability.

## Operating Context

1. **Zero-Friction Local Use:** Users can launch locally with a single command (`.\scripts\dev.ps1`) and generate real Thai neural podcasts immediately without needing Redis or a paid LLM API key (`QUEUE_BACKEND=local`, `LLM_PROVIDER=local_extractive`, `TTS_ENGINE=edge`).
2. **Optional Enhanced Scripting (BYOK):** Users who want conversational NotebookLM-style rewriting can select Google Gemini or any OpenAI-compatible endpoint (OpenAI, Groq, OpenRouter, Ollama) and supply an ephemeral API key per request.
3. **Production / DevOps Deployment:** The same codebase deploys via `docker compose up --build` with Nginx reverse proxy, FastAPI gateway, Redis + ARQ background worker, persistent volume storage, health/readiness probes, and Prometheus metrics.

## Core Behavior & Features (MVP Implemented)

- **Document Ingestion:**
  - Drag-and-drop `.pdf` upload (validated by `.pdf` extension, `%PDF` header, and 20 MB size limit) or direct text paste.
  - One-click built-in sample documents (Thai/English AI Research Paper and DevOps Lecture Notes) plus a reproducible 3-page sample PDF (`samples/demo-thai-ai-paper.pdf`).
  - Automatic stripping of repeated multi-page headers, footers, and page numbers.
- **Thai Text Preprocessing & Live Inspector:**
  - Repairs Thai PDF extraction artifacts (Windows/Word PUA glyphs `\uf700–\uf71a`, decomposed `ำ`, soft hyphens `\u00ad`, stray spaces before combining vowels/tone marks, broken English hyphens, markdown symbols, optional numeric citations `[1, 2]`).
  - Protects balanced brackets, numbers, currencies, percentages, versions, URLs, and mathematical formulas from being sliced across TTS chunks.
  - Dedicated **Thai NLP Inspector** tab for live interactive testing (`POST /api/preprocess/preview`) showing Raw vs TTS-Normalized chunks and detected Protected Spans.
- **Script Generation:**
  - Supports **2-Host Podcast** (`พี่มิน` + `น้องต้น`) and **Solo Explainer** modes.
  - Supports 3 styles (`conversational`, `academic`, `exam_prep`) and 3 lengths (`quick`, `standard`, `deep`).
  - Automatic graceful fallback to Smart Local Extractive summarization if a Cloud LLM key is omitted or the API fails.
- **Audio Synthesis, Mastering & Synced Playback:**
  - Synthesizes Thai Neural TTS chunks concurrently via `edge-tts` (`th-TH-PremwadeeNeural`, `th-TH-NiwatNeural`) with configurable speaking rate (`0.8x–1.25x`).
  - Stitches chunks via FFmpeg with speaker-switch pauses (`420ms` switch / `280ms` same speaker / `160ms` intra-turn), optional Studio Intro/Outro chime, and EBU R128 loudness normalization (`-16 LUFS`, 192kbps stereo MP3).
  - Extracts exact per-turn `start_sec`/`end_sec` via `ffprobe` to power **Synced Transcript Highlighting** and click-to-seek playback.
  - Supports inline **Script Editing & Re-synthesis** (`POST /api/jobs/{id}/resynthesize`) and export in `.mp3`, `.md`, and `.json`.
- **Real-Time Progress, Library & Observability:**
  - Real-time 5-stage progress via SSE (`/api/jobs/{id}/events`) with automatic polling fallback.
  - Persistent SQLite episode library with play/download/delete actions.
  - Stage-by-stage latency breakdown, **Real-Time Factor (RTF)**, and Prometheus `/metrics`.

## Constraints & Non-Goals (MVP)

- **Clean-Room Open-Source Code:** All Thai text normalization and chunking logic is written independently from scratch; no proprietary third-party or company code is referenced.
- **No Secret Storage:** BYOK LLM keys are never persisted to SQLite, disk, or response payloads.
- **No OCR for Image-Only PDFs in MVP:** Image-only scanned PDFs return a clear Thai error message; OCR ingestion is scheduled for Phase 2.
- **No Multi-Tenant Auth in MVP:** Designed for personal study, local studio, and single-team deployment; user accounts and cloud object storage are planned for Phase 3.

## Evidence on Hand (Verified 2026-12-24)

- **Backend Static & Automated Suite:** `ruff check app tests` (0 errors); `pytest -v` (**31/31 passed** covering Thai NLP regression, PUA/tone-mark repair, PyMuPDF header stripping, Solo/Duo/LLM fallback scripting, FFmpeg audio stitching, SSE streaming, resynthesis, and API security).
- **Frontend Verification:** `tsc --noEmit` (0 errors), `vitest run` (**4/4 passed**), `vite build` (clean production bundle).
- **Docker Config Check:** `docker compose config -q` (exit code 0).
- **Live End-to-End Test:** Uploaded `samples/demo-thai-ai-paper.pdf` through Vite proxy -> FastAPI -> live `edge-tts` -> `FFmpeg -16 LUFS`: streamed 13 SSE events, generated a valid **111.16s (2.67 MB)** 2-Host Thai MP3 at **RTF = 0.623x**, verified Prometheus `/metrics`.
- **Remaining Manual Check:** Visual interactive walkthrough in Chrome UI (deferred only because Chrome remote debugging port was not enabled during automated verification) and full `docker compose up --build` runtime test on Docker Desktop.

## Product Principles

1. **Thai Technical Readability First:** Numbers, formulas, brackets, and Thai–English switches must sound natural to human ears, not merely pass string serialization.
2. **Instant Local Gratification, Cloud-Ready Architecture:** Works out of the box with zero paid keys or external infrastructure, yet scales cleanly to Redis/ARQ + Docker + Cloud LLM without rewriting business logic.
3. **Inspectable AI Pipeline:** Show the user *how* text was cleaned, chunked, normalized, scripted, and timed — turning a black-box generator into a trustworthy study and engineering tool.
