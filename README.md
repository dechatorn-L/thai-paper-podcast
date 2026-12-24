# PodThai Studio — Thai Study / Paper-to-Podcast Generator

> แปลงสไลด์เรียน PDF, เปเปอร์วิจัย หรือโน้ตภาษาไทยปนอังกฤษ ให้เป็นพอดแคสต์เสียงภาษาไทยแบบ **เล่าคนเดียว (Solo)** หรือ **คุย 2 พิธีกร (2-Host Dialogue)** พร้อม **Synced Transcript**, **Thai Protected-Span Preprocessor**, **FFmpeg Loudness Mastering (-16 LUFS)** และโครงสร้าง **FastAPI + Redis/ARQ + Docker Compose + CI/CD**

---

## จุดเด่นของระบบ (Key Features)

1. **PDF & Text Ingestion (`PyMuPDF`)**
   - รองรับการลากวางไฟล์ PDF ภาษาไทย/อังกฤษ หรือวางข้อความโดยตรง
   - ลบ Header/Footer ที่ซ้ำทุกหน้าและเลขหน้าอัตโนมัติ (เช่น `Page 3 of 12`)
2. **Clean-Room Open-Source Thai TTS Preprocessor (`thai_text_engine.py`)**
   - แก้ปัญหาข้อความ PDF ไทยเพี้ยน (สระอำแยกนิคหิต, ช่องว่างก่อนสระลอย/วรรณยุกต์, Zero-width spaces, คำอังกฤษที่ถูกตัดด้วย `-` ข้ามบรรทัด)
   - **Protected-Span Detection:** ใช้ Stack-based balanced bracket parser และ pattern matcher ปกป้องไม่ให้ตัดผ่าตัวเลข (`1,250.50`, `98.5%`, `v2.1.0`), เงินตรา (`฿1,500`, `$49.99`), สูตร (`O(n log n)`, `SIM >= 0.89`), และวงเล็บ `(เช่น Flow Matching)`
   - **Thai Speech Normalization:** แปลงสัญลักษณ์ หน่วย (`5.3x` -> `5.3 เท่า`, `40%–70%` -> `40 ถึง 70 เปอร์เซ็นต์`, `120ms` -> `120 มิลลิวินาที`), ตัวย่อไทย (`พ.ศ.`, `รศ.ดร.`, `ม.ค.`, `ฯลฯ`) และเว้นวรรคขอบรอยต่อไทย-อังกฤษให้ออกเสียงลื่นไหล
   - มีหน้า **Thai NLP Inspector** ให้ทดลองและดู Raw vs TTS-Normalized + Protected Spans แบบเรียลไทม์
3. **Dual-Mode Podcast Script Generator (Solo & 2-Host)**
   - รองรับ 3 สไตล์ (`Conversational`, `Academic`, `Exam Prep`) และ 3 ระดับความยาว (`Quick`, `Standard`, `Deep`)
   - รองรับ **Google Gemini API** และ **OpenAI-Compatible API** (BYOK ต่อคำขอ — ไม่บันทึก API Key ลงฐานข้อมูล)
   - มี **Smart Local Extractive Fallback** (TF-IDF sentence ranking + conversational framing) ทำให้ใช้งานได้ทันที 100% แม้ไม่มี API Key หรือเมื่อ Cloud API ขัดข้อง
4. **Open-Source Neural TTS + FFmpeg Mastering**
   - ใช้ `edge-tts` เสียงไทย Neural (`th-TH-PremwadeeNeural` และ `th-TH-NiwatNeural`) รันแบบ Async Concurrency พร้อม Retry
   - รวมไฟล์เสียงด้วย **FFmpeg** เพิ่มช่วงเงียบคั่นจังหวะธรรมชาติระหว่างประโยค/สลับผู้พูด, Studio Intro/Outro Chime, ปรับความดังระดับพอดแคสต์ (`loudnorm -16 LUFS`) และคำนวณ Timestamp ของทุกช่วงบทพูดด้วย `ffprobe`
5. **Interactive Web Audio Studio (`React 19 + TypeScript + Tailwind v4`)**
   - เครื่องเล่นพอดแคสต์พร้อมเส้นคั่นช่วงบทพูด ปรับความเร็ว `0.75x–2.0x` ดาวน์โหลด `.mp3` / `.md` / `.json`
   - **Synced Transcript Highlighting:** ไฮไลต์บทพูดที่กำลังเล่นตามเวลาจริง คลิกข้ามไปฟังช่วงไหนก็ได้ และ **แก้ไขสคริปต์แล้วสั่งสังเคราะห์เสียงใหม่ (Re-synthesize)** ได้ทันที
6. **DevOps & Observability Ready**
   - Dual-mode Queue: `local` (asyncio worker pool สำหรับรันเดี่ยว) และ `redis` (**Redis + ARQ** แยก Container Worker)
   - Real-time Progress ผ่าน **Server-Sent Events (SSE)** (`/api/jobs/{id}/events`)
   - Endpoints สำหรับ Production: `/health`, `/ready`, `/metrics` (Prometheus: Stage Latency, Job Counters, Fallback Rate, **Real-Time Factor — RTF**)
   - Multi-stage Dockerfiles + `docker-compose.yml` + GitHub Actions CI

---

## สถาปัตยกรรมระบบ (Architecture)

```mermaid
flowchart LR
    U["Web Studio (React 19 + Vite/Nginx)"] -->|PDF / Text / BYOK| API["FastAPI Gateway (:8000)"]
    API -->|Enqueue Job| Q["Queue (Redis + ARQ / Local Asyncio)"]
    API -->|SSE /api/jobs/:id/events| U
    Q --> W["Async Podcast Worker"]
    W --> P1["1. PyMuPDF Extractor"]
    P1 --> P2["2. Thai Text Preprocessor & Chunker"]
    P2 --> P3["3. Script Generator (Gemini / OpenAI / Local)"]
    P3 --> P4["4. Edge-TTS Neural Voices"]
    P4 --> P5["5. FFmpeg -16 LUFS + ffprobe Timestamps"]
    P5 --> S["SQLite Metadata + MP3 / Script Artifacts"]
    API -->|GET /metrics| PM["Prometheus Observability"]
```

---

## การติดตั้งและรันใช้งาน (Quick Start)

### วิธีที่ 1: รันแบบ Local (ไม่ต้องเปิด Docker / Redis)

**ข้อกำหนดเบื้องต้น:** Python 3.11+, Node.js 20+, `uv`, และ `ffmpeg` บน `PATH`

```powershell
# 1. ติดตั้ง Backend
cd backend
uv venv .venv --python 3.11
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"

# 2. ติดตั้ง Frontend
cd ..\frontend
npm install

# 3. รันพร้อมกันทั้ง Backend (:8000) และ Frontend (:5173)
cd ..
.\scripts\dev.ps1
```

จากนั้นเปิดเบราว์เซอร์ที่ `http://localhost:5173` (และ FastAPI Swagger UI ที่ `http://localhost:8000/docs`)

### วิธีที่ 2: รันครบชุดแบบ Production ด้วย Docker Compose (`Redis + ARQ Worker + Nginx`)

```bash
cp .env.example .env
docker compose up --build
```

- Web Studio (Nginx): `http://localhost:8080`
- Backend API / OpenAPI: `http://localhost:8000/docs`
- Prometheus Metrics: `http://localhost:8000/metrics`

---

## API Endpoints หลัก

| Method | Path | คำอธิบาย |
| :--- | :--- | :--- |
| `GET` | `/health` | Liveness check + ตรวจสอบสถานะ FFmpeg, Queue และ TTS Engine |
| `GET` | `/ready` | Readiness check (SQLite, FFmpeg, Redis/Worker) |
| `GET` | `/metrics` | Prometheus metrics (Jobs, Stage Latency, Fallback, RTF) |
| `POST` | `/api/preprocess/preview` | ทดสอบ Thai Cleaner, Protected Spans และ Smart Chunker แบบเรียลไทม์ |
| `POST` | `/api/jobs/text` | ส่งข้อความเข้าคิวสร้างพอดแคสต์ (`202 Accepted`) |
| `POST` | `/api/jobs/pdf` | อัปโหลดไฟล์ PDF + JSON config เข้าคิวสร้างพอดแคสต์ |
| `POST` | `/api/jobs/{id}/resynthesize` | แก้ไขสคริปต์แล้วสั่งสังเคราะห์เสียงใหม่ด้วย FFmpeg |
| `GET` | `/api/jobs/{id}/events` | Stream ความคืบหน้าแบบเรียลไทม์ (Server-Sent Events) |
| `GET` | `/api/jobs/{id}/audio` | สตรีมหรือดาวน์โหลดไฟล์ `.mp3` |
| `GET` | `/api/jobs/{id}/script?format=md\|json` | ดาวน์โหลดสคริปต์พร้อม Timestamps |

---

## การรันชุดทดสอบ (Automated Testing)

```powershell
# Backend: Lint + Unit + Thai NLP Regression + PDF + FFmpeg API Integration
cd backend
.venv\Scripts\ruff.exe check app tests
.venv\Scripts\pytest.exe -v

# Frontend: TypeScript + Vitest + Production Build
cd ..\frontend
npm run typecheck
npm test
npm run build
```

---

## เอกสารประกอบโปรเจกต์ (Project Docs)

- [AGENTS.md](./AGENTS.md) — คู่มือสถาปัตยกรรม, คำสั่งรัน/ทดสอบ และข้อห้ามสำคัญสำหรับ Agent/ผู้พัฒนา
- [PRODUCT.md](./PRODUCT.md) — สเปกผลิตภัณฑ์, กลุ่มผู้ใช้, ขอบเขต MVP และหลักฐานผลการทดสอบ
- [DESIGN.md](./DESIGN.md) — ระบบออกแบบ UI (`Warm Broadcast Studio`), ชุดสี, ฟอนต์ และเลย์เอาต์
- [GLOSSARY.md](./GLOSSARY.md) — พจนานุกรมคำศัพท์ Thai NLP, Audio/TTS และ DevOps ประจำโปรเจกต์
- [docs/project-context.md](./docs/project-context.md) — บริบท เป้าหมายวิชา DevOps & Cloud, DevOps Checklist 6 ข้อ และคำค้นสำหรับ Portfolio
- [docs/roadmap.md](./docs/roadmap.md) — แผนพัฒนา 4 เฟส (Phase 1 MVP เสร็จแล้ว → Phase 2–4)
- [docs/adr/0001-architecture-and-thai-pdf-decisions.md](./docs/adr/0001-architecture-and-thai-pdf-decisions.md) — บันทึกการตัดสินใจเชิงสถาปัตยกรรม (ADR 0001–0004)

