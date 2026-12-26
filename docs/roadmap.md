# Roadmap — PodThai Studio

แผนพัฒนาครบทั้ง 4 เฟสสำหรับ **Thai Study / Paper-to-Podcast Generator** ตั้งแต่ MVP ใช้งานจริงไปจนถึงระบบ Local GPU TTS, Cloud Observability และ Multi-Paper Study Companion

คำศัพท์เฉพาะอ้างอิงจาก [GLOSSARY.md](../GLOSSARY.md) และการตัดสินใจด้านสถาปัตยกรรมอยู่ใน [docs/adr/](./adr/)

---

## เฟส 1: Core Pipeline, Web Studio & DevOps Foundation (✅ เสร็จ 2026-12-24)

**เป้าหมาย:** สร้างระบบแปลง PDF/ข้อความภาษาไทย–อังกฤษเป็นไฟล์พอดแคสต์ `.mp3` ที่ใช้งานได้จริงทันทีแบบ Zero-Friction พร้อมมาตรฐาน DevOps พื้นฐานครบชุด

**ส่งมอบแล้ว:**
- **PDF & Thai NLP Engine:** PyMuPDF extraction (แก้ปัญหาสระ/วรรณยุกต์ไทยหายจาก `sort=True`), ลบ Header/Footer/เลขหน้าซ้ำ, ซ่อม Thai PDF PUA glyphs (`\uf700–\uf71a`), Protected-Span smart chunker และ Thai TTS normalizer ([ADR 0002](./adr/0001-architecture-and-thai-pdf-decisions.md))
- **Script Generator:** รองรับ Solo & 2-Host, 3 สไตล์ (`conversational`, `academic`, `exam_prep`), 3 ระดับความยาว, Gemini & OpenAI-compatible BYOK + Smart Local Extractive fallback ([ADR 0003](./adr/0001-architecture-and-thai-pdf-decisions.md))
- **TTS & FFmpeg Mastering:** Edge-TTS เสียงไทย 2 พิธีกร (`Premwadee`, `Niwat`) + FFmpeg `loudnorm -16 LUFS` + Studio Chimes + `ffprobe` exact timestamps ([ADR 0004](./adr/0001-architecture-and-thai-pdf-decisions.md))
  - **ปรับ 2026-12-26:** เปลี่ยนเสียงเริ่มต้นของพิธีกร A เป็น `en-US-AvaMultilingualNeural` เพราะ `Premwadee` ตอบสำเร็จแค่ 2 จาก 12 ครั้งที่ทดสอบ (WebSocket ปิดด้วย code 1006) ขณะที่เสียงอื่นใช้ได้ปกติ
- **Async API & Web Studio:** FastAPI + SQLite WAL + Dual-Mode Queue (`local` / `redis` ARQ) + SSE live stepper + Synced Transcript & Inline Resynthesize + Thai NLP Inspector + Prometheus `/metrics`
- **DevOps & CI:** Multi-stage Dockerfiles, `docker-compose.yml`, GitHub Actions CI, และไฟล์ตัวอย่าง `samples/demo-thai-ai-paper.pdf`

---

## เฟส 2: Local Open-Source GPU TTS, OCR Fallback & Custom Pronunciation Dictionary (✅ เสร็จ 2026-12-24)

**เป้าหมาย:** เชื่อมโมเดล TTS แบบรันออฟไลน์บน GPU เครื่องเองจาก `cutcut`, ปิดช่องว่างไฟล์ PDF สแกนภาพ และเพิ่มพจนานุกรมคำอ่านเฉพาะทาง

**ส่งมอบแล้ว:**
- **Local GPU Open-Source TTS (`voicestudio` / `openbmb/VoxCPM2`):** เพิ่ม Pluggable Adapter ใน `tts_engine.py` เชื่อมกับ **VoiceStudio** (`http://localhost:3900/v1/audio/speech` + CLI fallback `voicestudio speak`) สำหรับโมเดล `openbmb/VoxCPM2` (`Apache-2.0`, 48 kHz CUDA) ที่ติดตั้งอยู่ใน `C:\Projects\GO_ON\cutcut\tools\VoiceStudio`, ดึงโปรไฟล์เสียงอัตโนมัติ (`/api/tts/engines`, `/api/voices`), และสลับกลับ Edge-TTS อัตโนมัติพร้อมนับ `podcast_tts_fallbacks_total` หากปิดแอปอยู่
  - **ปรับ 2026-12-26:** เอาออกจากเมนู Studio, `/api/voices` และ `/api/tts/engines` ก่อน deploy เพราะเครื่องที่ deploy ไม่มี GPU และแอป VoiceStudio ตัวเชื่อมต่อยังอยู่ในโค้ดและเรียกผ่าน API ได้
- **Scanned PDF OCR Fallback (`ocr_service.py`):** ตรวจจับหน้า PDF ภาพสแกน (< 20 chars) และถอดข้อความอัตโนมัติด้วย **Gemini Vision / OpenAI Vision (BYOK)** หรือ **Tesseract CLI (`tha+eng`)** พร้อมนับ `podcast_ocr_pages_total`
- **Custom Pronunciation Dictionary:** ตาราง SQLite `pronunciation_rules` + REST CRUD (`/api/pronunciations`) + UI จัดการและทดสอบคำอ่านสดในแท็บ **Thai NLP & พจนานุกรม**

---

## เฟส 3: Cloud Architecture, Observability Stack, Load Testing & IaC (✅ เสร็จ 2026-12-24)

**เป้าหมาย:** ยกระดับสู่ Production Cloud Architecture สำหรับนำเสนอในวิชา `Practical DevOps and Cloud Engineering` และ Portfolio

**ส่งมอบแล้ว:**
- **Object Storage & PostgreSQL Readiness:** เพิ่ม `backend/app/storage.py` รองรับ `LocalDiskStorage` และ `S3ObjectStorage` (MinIO / Cloudflare R2 / GCS S3-interop พร้อม Pure-Python AWS SigV4 PUT & Presigned GET URLs) + DDL `infra/postgres/init.sql`
- **Full Observability Stack (`docker-compose.observability.yml`):** เพิ่ม `prometheus`, `grafana` (Auto-provisioned Dashboard `podthai-studio-dashboard.json` แสดง P95 Stage Latency, RTF P50/P95, Active Jobs, OCR Pages และ Fallbacks), `minio`, และ `postgres`
- **Load Testing & Cost Report (`loadtest/`):** สคริปต์ `k6-script.js`, `locustfile.py` และ `run_local_benchmark.py` — วัดผลจริงได้ **146.5 RPS** (`P95 = 155.71 ms`) และ **avg RTF = 0.233x** (14.7 audio-min/wall-min) พร้อมตารางต้นทุนใน `README.md`
- **Cloud IaC & Automated CI/CD:** Terraform Cloud Run + GCS (`infra/terraform/`), `fly.toml`, VPS Caddy HTTPS (`infra/vps/Caddyfile`), อัปเกรด `.github/workflows/ci.yml` ด้วย Audio/RTF Regression Gate และเพิ่ม `.github/workflows/cd.yml` สำหรับ publish GHCR

---

## เฟส 4: Multi-Paper Study Companion & Podcast Distribution (✅ เสร็จ 2026-12-24)

**เป้าหมาย:** ต่อยอดจาก "เอกสารเดียวต่อตอน" เป็นเครื่องมือช่วยเรียนและทบทวนประจำวัน

**ส่งมอบแล้ว:**
- **Multi-PDF Comparative Synthesis (`POST /api/jobs/multi-pdf`):** อัปโหลด 2–5 ไฟล์ PDF พร้อมกันใน UI เพื่อสร้างพอดแคสต์เปรียบเทียบจุดเหมือน จุดต่าง และข้อสรุปร่วมในตอนเดียว
- **Active Recall Quiz Mode:** ปุ่มเปิด/ปิดใน Studio สร้างคำถามทบทวน 3 ข้อท้ายตอน (`turn_kind="recall_question"`) พร้อม **เว้นช่วงเงียบ 3.5 วินาที** ในไฟล์เสียงด้วย FFmpeg ก่อนเฉลย (`recall_answer`) และแสดง Badge ชัดเจนใน Transcript
- **Private RSS 2.0 + iTunes Feed (`rss_generator.py`):** Endpoints `/api/rss/info`, `/api/rss.xml` และ `/api/rss/{token}.xml` (รองรับ Token ป้องกันส่วนตัว) พร้อมปุ่มคัดลอกลิงก์ในแท็บ **คลัง & RSS Feed**

---

## หลักฐานการตรวจสอบล่าสุด

- **Backend (2026-12-26):** `ruff check app tests` 0 errors · `pytest -v` **82/82 passed** (ครอบคลุม Phase 1–4 ครบทุกโมดูล)
- **Frontend (2026-12-26):** `tsc --noEmit` 0 errors · `vitest run` **10/10 passed** · `vite build` ผ่าน
- **Docker Compose (2026-12-26):** `docker compose config -q` และ `docker compose -f docker-compose.yml -f docker-compose.observability.yml config -q` ผ่านทั้งคู่
- **Load Benchmark (2026-12-24):** `loadtest/run_local_benchmark.py` วัดได้ **146.5 RPS (P95 155.71 ms)** และ **8 concurrent jobs avg RTF = 0.233x**
- **หมายเหตุการรันสภาพแวดล้อมภายนอก:** Docker Desktop daemon ยังไม่ได้เปิดขณะรันทดสอบ และ Cloud Deploy จริงรอใส่ `gcp_project_id` / บัญชี Fly.io ของผู้ใช้
