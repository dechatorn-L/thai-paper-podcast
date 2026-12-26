# PodThai Studio — Thai Study / Paper-to-Podcast Generator

> แปลงสไลด์เรียน PDF (เดี่ยวหรือเปรียบเทียบหลายฉบับ), เปเปอร์วิจัย, PDF สแกนภาพ หรือโน้ตภาษาไทยปนอังกฤษ ให้เป็นพอดแคสต์เสียงภาษาไทยแบบ **เล่าคนเดียว (Solo)** หรือ **คุย 2 พิธีกร (2-Host Dialogue)** พร้อม **Local GPU TTS (`openbmb/VoxCPM2` ผ่าน VoiceStudio) + Microsoft Edge Neural TTS**, **พจนานุกรมคำอ่านเฉพาะทาง**, **Active Recall Quiz Mode**, **Private RSS 2.0 Feed**, **FFmpeg Loudness Mastering (-16 LUFS)** และชุด **Production DevOps (Redis/ARQ + MinIO/S3 + PostgreSQL + Prometheus/Grafana + Terraform + Load Tests + CI/CD)**

---

## จุดเด่นของระบบครบทั้ง 4 เฟส (Key Features)

1. **Single PDF, Multi-PDF Comparative Synthesis & Scanned PDF OCR Fallback**
   - รองรับการลากวางไฟล์ PDF เดี่ยว หรือ **อัปโหลดพร้อมกัน 2–5 ไฟล์ (`POST /api/jobs/multi-pdf`)** เพื่อสรุปเปรียบเทียบจุดเหมือน จุดต่าง และข้อสรุปร่วมในตอนเดียว
   - ลบ Header/Footer ที่ซ้ำทุกหน้าและเลขหน้าอัตโนมัติ (PyMuPDF ไม่ใช้ `sort=True` เพื่อรักษาสระและวรรณยุกต์ไทย 100%)
   - **Scanned PDF OCR Fallback (`ocr_service.py`):** ตรวจจับหน้า PDF ที่ไม่มีชั้นข้อความ (< 20 chars) และถอดข้อความอัตโนมัติผ่าน **Gemini Vision / OpenAI-Compatible Vision (BYOK)** หรือ **Tesseract CLI (`tha+eng`)**
2. **Clean-Room Open-Source Thai TTS Preprocessor & Custom Pronunciation Dictionary**
   - แก้ปัญหาข้อความ PDF ไทยเพี้ยน (PUA glyphs `\uf700–\uf71a`, สระอำแยกนิคหิต, ช่องว่างก่อนสระลอย/วรรณยุกต์, Zero-width spaces, คำอังกฤษที่ถูกตัดด้วย `-` ข้ามบรรทัด)
   - **Protected-Span Detection:** ปกป้องไม่ให้ตัดผ่าตัวเลข (`1,250.50`, `98.5%`, `v2.1.0`), เงินตรา (`฿1,500`, `$49.99`), สูตร (`O(n log n)`, `SIM >= 0.89`), และวงเล็บซ้อน
   - **Custom Pronunciation Dictionary (`/api/pronunciations`):** บันทึกคำอ่านเฉพาะทางลงฐานข้อมูล (เช่น `VoxCPM2 -> ว็อกซ์ซีพีเอ็มทู`, `PyMuPDF -> ไพมูพีดีเอฟ`, ชื่ออาจารย์/ตัวย่อคณะ) และทดสอบสดในแท็บ **Thai NLP & พจนานุกรม**
3. **Dual-Mode Podcast Script Generator + Active Recall Quiz Mode**
   - รองรับ Solo & 2-Host, 3 สไตล์ (`Conversational`, `Academic`, `Exam Prep`), 3 ระดับความยาว (`Quick`, `Standard`, `Deep`)
   - รองรับ **Google Gemini API** และ **OpenAI-Compatible API** (BYOK แบบ Ephemeral — ไม่บันทึก API Key ลงฐานข้อมูล) พร้อม **Smart Local Extractive Fallback** อัตโนมัติ
   - **Active Recall Mode:** เพิ่มช่วงคำถามทบทวน 3 ข้อท้ายตอนพร้อม **เว้นช่วงเงียบ 3.5 วินาที** ในไฟล์เสียงเพื่อให้ผู้ฟังลองนึกคำตอบก่อนฟังเฉลย
4. **Pluggable TTS Engines: Local GPU (`openbmb/VoxCPM2`) + Edge Neural + Offline Mock**
   - **Microsoft Edge Neural TTS (`edge`):** เสียงไทย `th-TH-PremwadeeNeural` & `th-TH-NiwatNeural` ฟรีและเร็วไม่ต้องใช้ GPU (Default)
   - **VoiceStudio Local GPU TTS (`voicestudio`):** เชื่อมต่อตรงกับ **VoiceStudio (`http://localhost:3900` / CLI `voicestudio`)** ที่ติดตั้งโมเดล **`openbmb/VoxCPM2` (`Apache-2.0`, 48 kHz CUDA)** จาก `C:\Projects\GO_ON\cutcut\tools\VoiceStudio` พร้อมดึงโปรไฟล์เสียงที่บันทึกไว้ (เช่น `Taokon TK`, `Demo Voice`) และสลับกลับ Edge-TTS อัตโนมัติหากปิดแอป VoiceStudio อยู่ (`podcast_tts_fallbacks_total`)
   - **FFmpeg Audio Mastering:** รวมเสียงพร้อมจังหวะเว้นวรรคตามธรรมชาติ + ช่วงเว้นคิด Active Recall + Studio Intro/Outro Chime + ปรับความดัง **EBU R128 `-16 LUFS`** และคำนวณ Timestamp รายประโยคด้วย `ffprobe`
5. **Interactive Studio UI & Private Podcast RSS Feed**
   - เครื่องเล่นพอดแคสต์ + **Synced Transcript Highlighting** (แสดง Badge คำถาม/เฉลย Active Recall) + **แก้ไขสคริปต์และสั่งสังเคราะห์เสียงใหม่ (Re-synthesize)**
   - **Private RSS 2.0 + iTunes Podcast Feed (`/api/rss.xml` และ `/api/rss/{token}.xml`):** คัดลอกลิงก์ไปเปิดฟังตอนที่สร้างไว้ใน Apple Podcasts / Pocket Casts / AntennaPod บนมือถือได้ทันที
6. **Production Cloud, Observability & DevOps Stack**
   - Dual-Mode Queue (`local` / `redis` ARQ), Pluggable Object Storage (`local` / S3-compatible **MinIO / Cloudflare R2 / GCS** พร้อม SigV4 Presigned URLs), PostgreSQL Schema (`infra/postgres/init.sql`)
   - **Prometheus + Grafana Dashboard** (`docker-compose.observability.yml`) แสดง P95 Stage Latency, RTF P50/P95, Active Jobs, OCR Pages, และ LLM/TTS Fallback Rate
   - **IaC & Cloud Deploy Ready:** Terraform Cloud Run + GCS (`infra/terraform/`), Fly.io (`fly.toml`), VPS Caddy Auto-HTTPS (`infra/vps/Caddyfile`), GitHub Actions CI (พร้อม Audio/RTF Regression Gate) และ CD (`cd.yml`)

---

## สถาปัตยกรรมระบบ (Architecture)

```mermaid
flowchart LR
    U["Web Studio (React 19 + Vite/Nginx)"] -->|Single/Multi-PDF / Text / BYOK| API["FastAPI Gateway (:8000)"]
    U -->|RSS 2.0 Feed| POD["Podcast Apps (Apple / Pocket Casts)"]
    API -->|Enqueue Job| Q["Queue (Redis + ARQ / Local Asyncio)"]
    API -->|SSE /api/jobs/:id/events| U
    Q --> W["Async Podcast Worker"]
    W --> P1["1. PyMuPDF + Vision/Tesseract OCR"]
    P1 --> P2["2. Thai Text Preprocessor + Custom Dictionary"]
    P2 --> P3["3. Script Generator + Active Recall Quiz"]
    P3 --> P4["4. Pluggable TTS (Edge / VoiceStudio VoxCPM2 / Mock)"]
    P4 --> P5["5. FFmpeg -16 LUFS + 3.5s Recall Pauses"]
    P5 --> S["SQLite/PostgreSQL + Local/S3 (MinIO/R2) Storage"]
    API -->|GET /metrics| PM["Prometheus (:9090) -> Grafana (:3000)"]
```

---

## การติดตั้งและรันใช้งาน (Quick Start)

### วิธีที่ 1: รันแบบ Local Dev (รองรับทั้ง Edge-TTS และ VoiceStudio `VoxCPM2` บนเครื่อง)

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

**หากต้องการใช้โมเดล Local GPU `openbmb/VoxCPM2` (จาก `cutcut`):**
1. เปิดแอป **VoiceStudio** (`C:\Projects\GO_ON\cutcut\tools\VoiceStudio\VoiceStudio.exe`) เพื่อให้ local backend ฟังอยู่ที่ `http://localhost:3900` (หรือเรียกผ่าน CLI `voicestudio` ที่อยู่ใน `PATH` อัตโนมัติ)
2. ในหน้า Studio เลือก **โมเดลเสียงสังเคราะห์ = `VoiceStudio Local GPU · openbmb/VoxCPM2`** และเลือกโปรไฟล์เสียง (เช่น `Taokon TK`) หรือตั้งค่า `TTS_ENGINE=voicestudio` ใน `.env`

### วิธีที่ 2: Docker Compose Production + Full Observability (`Prometheus + Grafana + MinIO + PostgreSQL`)

```bash
cp .env.example .env

# Core Stack (Redis + API + ARQ Worker + Nginx Frontend)
docker compose up --build

# Full Production + Observability Stack (+ PostgreSQL + MinIO S3 + Prometheus + Grafana)
docker compose -f docker-compose.yml -f docker-compose.observability.yml up --build
```

- Web Studio (Nginx): `http://localhost:8080`
- Backend API / OpenAPI: `http://localhost:8000/docs`
- Prometheus: `http://localhost:9090` | Grafana Dashboard: `http://localhost:3000` (`admin` / `podthai-grafana`)
- MinIO S3 Console: `http://localhost:9001` (`podthaiadmin` / `podthaiadmin123`)

---

## ผลการทดสอบโหลดและประมาณการต้นทุน (Load Testing & Cost Report)

รันทดสอบจริงด้วย `backend\.venv\Scripts\python.exe loadtest\run_local_benchmark.py` (พร้อมสคริปต์ [loadtest/k6-script.js](./loadtest/k6-script.js) และ [loadtest/locustfile.py](./loadtest/locustfile.py)):

### 1. Throughput & Latency Benchmark (Measured 2026-12-24)

| Workload | Concurrency | Throughput / Volume | P50 Latency | P95 Latency | P99 / Avg RTF |
| :--- | :---: | :--- | :---: | :---: | :---: |
| `POST /api/preprocess/preview` (100 reqs) | 20 | **146.5 RPS** | 117.56 ms | **155.71 ms** | P99: 175.01 ms |
| Async Podcast Pipeline (`duo`/`solo` + Active Recall, 8 jobs) | 4 workers | **278.72s audio** in 18.96s (**14.7x** wall-min) | Ingest 53.41 ms | — | **Avg RTF = 0.233x** (Max 0.310x) |
| Live E2E `samples/demo-thai-ai-paper.pdf` (Edge-TTS + FFmpeg) | 1 job | **111.16s MP3** (2.67 MB, 13 SSE events) | — | — | **RTF = 0.623x** |

### 2. ประมาณการต้นทุนต่อ 1,000 นาทีเสียงพอดแคสต์ (~150,000 คำไทย)

| โหมดการทำงาน | Script Engine | TTS Engine | Storage & Compute | ต้นทุนโดยประมาณ / 1,000 นาทีเสียง |
| :--- | :--- | :--- | :--- | :---: |
| **Zero-Cost Local / Edge** | `local_extractive` (\$0) | `Edge-TTS` (\$0) | Local / Free-tier VPS | **\$0.00** |
| **Local GPU High-Fidelity** | `local_extractive` หรือ Ollama | **VoiceStudio `VoxCPM2`** (RTX 3060) | ค่าไฟเครื่อง Local (~170W) | **~\$0.15 – \$0.40** |
| **Cloud Production (Gemini + R2)** | `gemini-2.5-flash` (BYOK) | `Edge-TTS` | Cloud Run + Cloudflare R2 (1.5 GB) | **~\$0.45 – \$1.10** |

---

## API Endpoints หลัก

| Method | Path | คำอธิบาย |
| :--- | :--- | :--- |
| `GET` | `/health` · `/ready` · `/metrics` | Liveness, Readiness (DB/FFmpeg/Queue) และ Prometheus Metrics |
| `GET` | `/api/tts/engines` · `/api/voices` | ตรวจสอบสถานะ TTS Engines (Edge / VoiceStudio VoxCPM2 / Mock) และรายชื่อเสียง |
| `GET/POST/DELETE` | `/api/pronunciations` | จัดการพจนานุกรมคำอ่านเฉพาะทาง (Custom Pronunciation Dictionary) |
| `POST` | `/api/preprocess/preview` | ทดสอบ Thai Cleaner, Dictionary, Protected Spans และ Smart Chunker |
| `POST` | `/api/jobs/text` · `/api/jobs/pdf` | สร้างพอดแคสต์จากข้อความหรือไฟล์ PDF เดี่ยว (รองรับ OCR Fallback) |
| `POST` | `/api/jobs/multi-pdf` | อัปโหลด 2–5 ไฟล์ PDF เพื่อสร้างพอดแคสต์เปรียบเทียบ (Multi-Paper Synthesis) |
| `POST` | `/api/jobs/{id}/resynthesize` | แก้ไขสคริปต์แล้วสั่งสังเคราะห์เสียงใหม่ด้วย FFmpeg |
| `GET` | `/api/jobs/{id}/events` | Stream ความคืบหน้าแบบเรียลไทม์ (Server-Sent Events) |
| `GET` | `/api/jobs/{id}/audio` · `/script` | สตรีม/ดาวน์โหลด `.mp3` (รองรับ S3 Presigned Redirect) และสคริปต์ `.md`/`.json` |
| `GET` | `/api/rss/info` · `/api/rss.xml` · `/api/rss/{token}.xml` | Private RSS 2.0 + iTunes Podcast Feed สำหรับแอปพอดแคสต์บนมือถือ |

---

## การรันชุดทดสอบ (Automated Testing)

```powershell
# Backend: Lint + 40 Unit/Regression/Integration Tests (Phase 1–4)
cd backend
.venv\Scripts\ruff.exe check app tests
.venv\Scripts\pytest.exe -v

# Frontend: TypeScript + 6 Vitest Tests + Production Build
cd ..\frontend
npm run typecheck
npm test
npm run build

# Load Benchmark & Docker Compose Validation
cd ..
backend\.venv\Scripts\python.exe loadtest\run_local_benchmark.py
docker compose config -q
docker compose -f docker-compose.yml -f docker-compose.observability.yml config -q
```

---

## เอกสารประกอบโปรเจกต์ (Project Docs)

- [AGENTS.md](./AGENTS.md) — คู่มือสถาปัตยกรรม, คำสั่งรัน/ทดสอบ และข้อห้ามสำคัญสำหรับ Agent/ผู้พัฒนา
- [PRODUCT.md](./PRODUCT.md) — สเปกผลิตภัณฑ์, กลุ่มผู้ใช้, ความสามารถครบ 4 เฟส และหลักฐานผลการทดสอบ
- [DESIGN.md](./DESIGN.md) — ระบบออกแบบ UI (`Warm Broadcast Studio`), ชุดสี, ฟอนต์ และเลย์เอาต์
- [GLOSSARY.md](./GLOSSARY.md) — พจนานุกรมคำศัพท์ Thai NLP, Audio/TTS และ DevOps ประจำโปรเจกต์
- [docs/project-context.md](./docs/project-context.md) — บริบท เป้าหมายวิชา DevOps & Cloud, DevOps Checklist 6 ข้อ และคำค้นสำหรับ Portfolio
- [docs/roadmap.md](./docs/roadmap.md) — สถานะการพัฒนาครบทั้ง 4 เฟส
- [docs/adr/0001-architecture-and-thai-pdf-decisions.md](./docs/adr/0001-architecture-and-thai-pdf-decisions.md) — บันทึกการตัดสินใจเชิงสถาปัตยกรรม (ADR 0001–0004)
