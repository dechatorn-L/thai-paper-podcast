# PodThai Studio — Thai Study / Paper-to-Podcast Generator

> แปลงสไลด์เรียน PDF (เดี่ยวหรือเปรียบเทียบหลายฉบับ), เปเปอร์วิจัย, PDF สแกนภาพ หรือโน้ตภาษาไทยปนอังกฤษ ให้เป็นพอดแคสต์เสียงภาษาไทยแบบ **เล่าคนเดียว (Solo)** หรือ **คุย 2 พิธีกร (2-Host Dialogue)** พร้อม **Microsoft Edge Neural TTS**, **พจนานุกรมคำอ่านเฉพาะทาง**, **Active Recall Quiz Mode**, **Private RSS 2.0 Feed**, **FFmpeg Loudness Mastering (-16 LUFS)** และชุด **Production DevOps (Redis/ARQ + MinIO/S3 + PostgreSQL + Prometheus/Grafana + Terraform + Load Tests + CI/CD)**

---

## จุดเด่นของระบบครบทั้ง 4 เฟส (Key Features)

1. **Single PDF, Multi-PDF Comparative Synthesis & Scanned PDF OCR Fallback**
   - รองรับการลากวางไฟล์ PDF เดี่ยว หรือ **อัปโหลดพร้อมกัน 2–5 ไฟล์ (`POST /api/jobs/multi-pdf`)** เพื่อสรุปเปรียบเทียบจุดเหมือน จุดต่าง และข้อสรุปร่วมในตอนเดียว
   - ลบ Header/Footer ที่ซ้ำทุกหน้าและเลขหน้าอัตโนมัติ (PyMuPDF ไม่ใช้ `sort=True` เพื่อรักษาสระและวรรณยุกต์ไทย 100%)
   - **Scanned PDF OCR Fallback (`ocr_service.py`):** ตรวจจับหน้า PDF ที่ไม่มีชั้นข้อความ (< 20 chars) และถอดข้อความอัตโนมัติผ่าน **Gemini Vision / OpenAI-Compatible Vision (BYOK)** หรือ **Tesseract CLI (`tha+eng`)** อ่านได้ไฟล์ละไม่เกิน 12 หน้าสแกน ถ้ามีหน้าที่ยังไม่ได้อ่าน หน้าฟังของตอนนั้นจะบอกจำนวน
2. **Clean-Room Open-Source Thai TTS Preprocessor & Custom Pronunciation Dictionary**
   - แก้ปัญหาข้อความ PDF ไทยเพี้ยน (PUA glyphs `\uf700–\uf71a`, สระอำแยกนิคหิต, ช่องว่างก่อนสระลอย/วรรณยุกต์, Zero-width spaces, คำอังกฤษที่ถูกตัดด้วย `-` ข้ามบรรทัด)
   - **Protected-Span Detection:** ปกป้องไม่ให้ตัดผ่าตัวเลข (`1,250.50`, `98.5%`, `v2.1.0`), เงินตรา (`฿1,500`, `$49.99`), สูตร (`O(n log n)`, `SIM >= 0.89`), และวงเล็บซ้อน
   - **Custom Pronunciation Dictionary (`/api/pronunciations`):** บันทึกคำอ่านเฉพาะทางลงฐานข้อมูล (เช่น `VoxCPM2 -> ว็อกซ์ซีพีเอ็มทู`, `PyMuPDF -> ไพมูพีดีเอฟ`, ชื่ออาจารย์/ตัวย่อคณะ) และทดสอบสดในแท็บ **Thai NLP & พจนานุกรม**
3. **Dual-Mode Podcast Script Generator + Active Recall Quiz Mode**
   - รองรับ Solo & 2-Host, 3 สไตล์ (`Conversational`, `Academic`, `Exam Prep`), 3 ระดับความยาว (`Quick`, `Standard`, `Deep`)
   - รองรับ **Google Gemini API** และ **OpenAI-Compatible API** (BYOK แบบ Ephemeral — ไม่บันทึก API Key ลงฐานข้อมูล) พร้อม **Smart Local Extractive Fallback** อัตโนมัติ
   - **Active Recall Mode:** เพิ่มช่วงคำถามทบทวน 3 ข้อท้ายตอนพร้อม **เว้นช่วงเงียบ 3.5 วินาที** ในไฟล์เสียงเพื่อให้ผู้ฟังลองนึกคำตอบก่อนฟังเฉลย
4. **Pluggable TTS Engines: Edge Neural + Offline Mock**
   - **Microsoft Edge Neural TTS (`edge`, ค่าเริ่มต้น):** พิธีกร A ใช้ `en-US-AvaMultilingualNeural` และพิธีกร B ใช้ `th-TH-NiwatNeural` ถ้าไม่เลือกเอง จะเปลี่ยนเป็น `th-TH-PremwadeeNeural` หรือ `en-US-AndrewMultilingualNeural` ก็ได้ ใช้ฟรี ไม่ต้องมี GPU หรือ API key แต่เครื่องที่รัน backend ต้องต่ออินเทอร์เน็ต ถ้าเสียงใดล่ม ระบบจะสลับไปเสียงสำรองเองและนับไว้ใน `podcast_tts_fallbacks_total`
   - **Offline Mock (`mock`):** เสียงสัญญาณจำลองจาก FFmpeg ไม่ใช่เสียงพูด ใช้กับ CI และ load test
   - **FFmpeg Audio Mastering:** รวมเสียงพร้อมจังหวะเว้นวรรคตามธรรมชาติ + ช่วงเว้นคิด Active Recall + Studio Intro/Outro Chime + ปรับความดัง **EBU R128 `-16 LUFS`** และคำนวณ Timestamp รายประโยคด้วย `ffprobe`
5. **Interactive Studio UI & Private Podcast RSS Feed**
   - เครื่องเล่นพอดแคสต์ + **Synced Transcript Highlighting** (แสดง Badge คำถาม/เฉลย Active Recall) + **แก้ไขสคริปต์และสั่งสังเคราะห์เสียงใหม่ (Re-synthesize)**
   - **Private RSS 2.0 + iTunes Podcast Feed (`/api/rss.xml` และ `/api/rss/{token}.xml`):** คัดลอกลิงก์ไปเปิดฟังตอนที่สร้างไว้ใน Apple Podcasts / Pocket Casts / AntennaPod บนมือถือได้ทันที
6. **Production Cloud, Observability & DevOps Stack**
   - Dual-Mode Queue (`local` / `redis` ARQ), Pluggable Object Storage (`local` / S3-compatible **MinIO / Cloudflare R2 / GCS** ลงชื่อคำขอด้วย SigV4 และให้ API สตรีมเสียงจาก bucket ส่วนตัว), ฐานข้อมูล SQLite (ค่าเริ่มต้น) หรือ PostgreSQL เมื่อตั้ง `DATABASE_URL`
   - **Prometheus + Grafana Dashboard** (`docker-compose.observability.yml`) แสดง P95 Stage Latency, RTF P50/P95, Active Jobs, OCR Pages, และ LLM/TTS Fallback Rate พร้อม Prometheus alert 4 กฎ
   - **IaC & Cloud Deploy Ready:** Terraform Cloud Run + GCS (`infra/terraform/`), Fly.io (`backend/fly.toml`), VPS Caddy Auto-HTTPS (`infra/vps/Caddyfile`), GitHub Actions CI (พร้อม Audio/RTF Regression Gate) และ CD (`cd.yml`)

---

## สถาปัตยกรรมระบบ (Architecture)

```mermaid
flowchart LR
    U["Web Studio (React 19 + Vite/Nginx)"] -->|Single/Multi-PDF / Text / BYOK| API["FastAPI Gateway (:8000)"]
    U -->|RSS 2.0 Feed| POD["Podcast Apps (Apple / Pocket Casts)"]
    API -->|Enqueue Job| Q1["Queue podthai:text (Redis + ARQ / Local Asyncio)"]
    API -->|SSE /api/jobs/:id/events| U
    subgraph TW["text-worker"]
        P1["1. PyMuPDF + Vision/Tesseract OCR"] --> P2["2. Thai Text Preprocessor + Custom Dictionary"]
        P2 --> P3["3. Script Generator + Active Recall Quiz"]
    end
    subgraph AW["audio-worker"]
        P4["4. Pluggable TTS (Edge / Mock)"] --> P5["5. FFmpeg -16 LUFS + 3.5s Recall Pauses"]
    end
    Q1 --> P1
    P3 -->|job ID only| Q2["Queue podthai:audio"]
    API -->|Resynthesize| Q2
    Q2 --> P4
    P3 -->|script| S["SQLite/PostgreSQL + Local/S3 (MinIO/R2) Storage"]
    P5 --> S
    API -->|GET /metrics| PM["Prometheus (:9090) -> Grafana (:3000)"]
    TW & AW -->|progress events| R["Redis Pub/Sub"] --> API
    TW -->|:9100/metrics| PM
    AW -->|:9100/metrics| PM
```

---

## การติดตั้งและรันใช้งาน (Quick Start)

### วิธีที่ 1: รันแบบ Local Dev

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

**เสียง VoiceStudio (`openbmb/VoxCPM2`):** ไม่มีในเมนูของหน้า Studio แล้ว เพราะใช้ได้เฉพาะเครื่องที่มี GPU และเปิดแอป VoiceStudio อยู่ ซึ่งเครื่องที่ deploy ไม่มี ตัวเชื่อมต่อยังอยู่ในโค้ด ถ้าจะทดลองบนเครื่องที่มีแอปนี้ ให้เรียก API โดยใส่ `"tts_engine": "voicestudio"` ใน config ของงาน

### วิธีที่ 2: Docker Compose Production + Full Observability (`Prometheus + Grafana + MinIO + PostgreSQL`)

```bash
cp .env.example .env   # stack เต็มต้องใส่ S3_ACCESS_KEY_ID, S3_SECRET_ACCESS_KEY และ GRAFANA_PASSWORD ในไฟล์นี้ก่อน

# Core Stack (Redis + API + ARQ Text/Audio Workers + Nginx Frontend)
docker compose up --build

# Full Production + Observability Stack (+ PostgreSQL + MinIO S3 + Prometheus + Grafana)
docker compose -f docker-compose.yml -f docker-compose.observability.yml up --build
```

- Web Studio (Nginx): `http://localhost:8080`
- Backend API / OpenAPI: `http://localhost:8000/docs`
- Prometheus: `http://localhost:9090` | Grafana Dashboard: `http://localhost:3000` (ผู้ใช้ `admin` รหัสคือ `GRAFANA_PASSWORD`)
- MinIO S3 Console: `http://localhost:9001` (ผู้ใช้ `S3_ACCESS_KEY_ID` รหัสคือ `S3_SECRET_ACCESS_KEY`)

Core Stack เก็บข้อมูลใน SQLite ถ้าไม่ได้ตั้ง `DATABASE_URL` ส่วน stack เต็มใช้ PostgreSQL แอปสร้างตารางให้เอง แต่ไม่ย้ายตอนเก่าจากฐานข้อมูลเดิมมาให้ ถ้าสลับ stack รายการตอนจะเป็นคนละชุดกัน

งานหนึ่งตอนผ่าน worker สองตัว `text-worker` อ่านเอกสารและเขียนสคริปต์ แล้วส่งต่อให้ `audio-worker` สังเคราะห์เสียง ถ้าเสียงล้มเหลว ระบบลองใหม่ให้เองรวมไม่เกิน 3 ครั้งโดยไม่เรียก LLM ซ้ำ เพิ่มจำนวนแยกกันได้ เช่น `--scale audio-worker=2` ถ้ารันเองนอก Docker และอยากใช้โปรเซสเดียว `arq app.worker.WorkerSettings` ทำทั้งสองคิว

ใน stack เต็ม API กับ worker ไม่แชร์ดิสก์กัน PDF ที่อัปโหลดพักอยู่ใน MinIO จนเขียนสคริปต์เสร็จแล้วถูกลบ จึงแยก worker ไปรันอีกเครื่องได้ถ้าทุกเครื่องต่อ Redis, PostgreSQL และ S3 ชุดเดียวกัน (ต้องใช้ Docker Compose 2.24 ขึ้นไป)

Prometheus มี alert 4 กฎ ดูได้ที่ `http://localhost:9090/alerts` คือ API หรือ worker หายไปเกิน 1 นาที, งานล้มเหลวเกิน 20%, สร้างเสียงช้ากว่าเวลาฟังจริง และต้องใช้เสียงสำรองบ่อย ตอนนี้ยังไม่ส่งแจ้งเตือนออกไปไหน ถ้าอยากให้ส่งเข้าอีเมลหรือแชตต้องต่อ Alertmanager เพิ่ม

Prometheus, Grafana และ MinIO เปิดได้จากเครื่องที่รัน Docker เท่านั้น ถ้ารันบน VPS ให้ต่อผ่าน SSH เช่น `ssh -L 3000:localhost:3000 user@server`

### ก่อนเปิดให้คนอื่นเข้าผ่านอินเทอร์เน็ต

- ตั้ง `APP_PASSWORD` เป็นรหัสยาวๆ เบราว์เซอร์จะถามรหัสก่อนใช้งาน (ชื่อผู้ใช้ใส่อะไรก็ได้) ถ้าเว้นว่าง ใครก็ดู ฟัง และลบตอนได้
- ใช้ผ่าน HTTPS เท่านั้น เพราะรหัสถูกส่งไปกับทุกคำขอ
- ถ้าจะฟังผ่านแอปพอดแคสต์ ให้ตั้ง `RSS_FEED_TOKEN` ด้วย ลิงก์ฟีดที่มี token เปิดฟีดและเสียงได้โดยไม่ต้องใส่รหัส จึงไม่ควรส่งต่อให้คนอื่น
- ใน Docker ผู้ใช้ตั้ง Base URL ของ LLM ได้เฉพาะที่อยู่ใน `LLM_ALLOWED_ORIGINS` ถ้าจะใช้ Ollama ให้เพิ่ม `http://host.docker.internal:11434`
- `/health`, `/ready` และ `/metrics` ไม่ถามรหัส เพราะใช้ตรวจสถานะระบบ และไม่มีเนื้อหาของตอน
- เว้น `S3_PUBLIC_BASE_URL` ว่างไว้ API จะส่งเสียงจาก S3 ให้เองและ bucket เป็นส่วนตัวได้ ถ้าตั้งค่านี้ ผู้ฟังจะถูกส่งไปที่ bucket โดยตรงโดยไม่ผ่าน `APP_PASSWORD` และให้เปิดสาธารณะเฉพาะโฟลเดอร์ `episodes/` เพราะ `inputs/` เก็บ PDF ของผู้ใช้จนกว่าจะเขียนสคริปต์เสร็จ

### Deploy ขึ้น Fly.io หรือ Cloud Run

- Fly.io: ตั้งรหัสด้วย `fly secrets set APP_PASSWORD=<รหัสยาวๆ>` แล้วสั่ง `fly deploy` จากโฟลเดอร์ `backend/` ไม่ใช่จากโฟลเดอร์หลัก ไฟล์นี้ deploy เฉพาะ API ยังไม่มีหน้าเว็บ
- Cloud Run: ใช้ไฟล์ใน `infra/terraform/` ไฟล์นี้ยังไม่ได้ส่ง `DATABASE_URL` ให้ API ฐานข้อมูลจึงยังเป็น SQLite ในเครื่องที่รัน และรายการตอนหายเมื่อเครื่องรีสตาร์ตหรือ deploy ใหม่ ตอนนี้ยังใช้จริงไม่ได้ครบ เพราะหน้าเว็บยังต่อกับ API ไม่ได้และยังไม่ได้ใส่คีย์ S3 (งานที่ 6 ใน [แผนเฟส 5](./docs/phase5-cloud-devops-plan.md))
- ทั้งสองแบบเปิดเครื่องไว้หนึ่งเครื่องตลอดเวลา เพราะงานสร้างเสียงทำอยู่ในโปรเซสเดียวกับ API ถ้าเครื่องดับตอนไม่มีคนเข้า งานจะหยุดกลางทาง จึงมีค่าใช้จ่ายแม้ไม่มีคนใช้
- ราคาที่เช็กเมื่อ 2026-12-27: Cloud Run ขนาด 2 vCPU / 2 GiB ตามที่ตั้งไว้ ตกราว \$98 ต่อเดือนที่ราคาฐาน และสิงคโปร์อยู่ในกลุ่มที่แพงกว่านั้น ส่วน Fly.io เครื่อง 1 vCPU / 1 GB ในสิงคโปร์อยู่ที่ \$8.50 ต่อเดือน (ไฟล์ของเราใช้ 2 vCPU / 1 GB) ดูราคาจริงก่อน deploy ที่ [Cloud Run](https://cloud.google.com/run/pricing) และ [Fly.io](https://fly.io/docs/about/pricing/)

---

## ผลการทดสอบโหลดและประมาณการต้นทุน (Load Testing & Cost Report)

ทดสอบสองแบบ คือ stack เต็มบน Docker ด้วย [loadtest/k6-script.js](./loadtest/k6-script.js) และ API เดี่ยวด้วย `backend\.venv\Scripts\python.exe loadtest\run_local_benchmark.py` ส่วน [loadtest/locustfile.py](./loadtest/locustfile.py) มีให้ใช้แทน `k6` ได้

### 1. Stack เต็มบน Docker ด้วย k6 (Measured 2026-12-27)

ยิงผ่าน nginx เข้า API, Redis, PostgreSQL, MinIO และ worker จริง ไต่จาก 1 ถึง 25 ผู้ใช้พร้อมกันใน 40 วินาที ใช้เสียง mock จึงไม่รวมเวลารอบริการเสียงของ Edge เครื่องทดสอบคือ Ryzen 7 5800H (16 threads) ซึ่งรัน `k6` ไปพร้อมกันด้วย

```powershell
k6 run -e BASE_URL=http://localhost:8080 loadtest/k6-script.js
```

| คำขอ | จำนวน | ล้มเหลว | P50 | P95 | P99 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| ทั้งหมด (92 คำขอต่อวินาที) | 3,714 | **0** | 3.33 ms | **10.57 ms** | 22.98 ms |
| `POST /api/preprocess/preview` | 1,685 | 0 | 4.30 ms | **12.50 ms** | 24.13 ms |
| `POST /api/jobs/text` | 344 | 0 | 6.06 ms | **20.83 ms** | 31.42 ms |

สคริปต์เว้น 0.3 วินาทีต่อรอบ ตัวเลข 92 คำขอต่อวินาทีจึงเป็นโหลดที่ส่งเข้าไป ไม่ใช่เพดานของระบบ

งานเข้ามาเร็วกว่าที่ worker ทำทัน จึงวัดต่อว่าไล่คิวได้เร็วแค่ไหนเมื่อเพิ่ม `audio-worker` ทั้ง 344 ตอน (เสียงเฉลี่ย 9.3 วินาที) เสร็จครบ ไม่มีงานหาย และ RTF เฉลี่ย 0.179x (สูงสุด 0.324x)

| `audio-worker` | ตอนต่อนาที | เทียบกับ 1 ตัว |
| :---: | :---: | :---: |
| 1 | 80 | 1.0x |
| 2 | 151 | 1.9x |
| 4 | 215 | 2.7x |

`audio-worker` หนึ่งตัวใช้ CPU ราว 4 cores พอเพิ่มเป็น 4 ตัว CPU ของเครื่องนี้น่าจะเต็มแล้ว ความเร็วจึงไม่เพิ่มตามจำนวน

![Grafana ระหว่างทดสอบโหลด: งานสำเร็จครบ 345 ตอน (รวมงานทดสอบ 1 ตอน) ไม่มี fallback และ RTF ต่ำกว่า 1](./docs/assets/grafana-k6-load.png)

### 2. API เดี่ยวและ `local` queue บนเครื่อง dev (Measured 2026-12-24)

| Workload | Concurrency | Throughput / Volume | P50 Latency | P95 Latency | P99 / Avg RTF |
| :--- | :---: | :--- | :---: | :---: | :---: |
| `POST /api/preprocess/preview` (100 reqs) | 20 | **146.5 RPS** | 117.56 ms | **155.71 ms** | P99: 175.01 ms |
| Async Podcast Pipeline (`duo`/`solo` + Active Recall, 8 jobs) | 4 workers | **278.72s audio** in 18.96s (**14.7x** wall-min) | Ingest 53.41 ms | — | **Avg RTF = 0.233x** (Max 0.310x) |
| Live E2E `samples/demo-thai-ai-paper.pdf` (Edge-TTS + FFmpeg) | 1 job | **111.16s MP3** (2.67 MB, 13 SSE events) | — | — | **RTF = 0.623x** |

### 3. ประมาณการต้นทุนต่อ 1,000 นาทีเสียงพอดแคสต์ (~150,000 คำไทย)

| โหมดการทำงาน | Script Engine | TTS Engine | Storage & Compute | ต้นทุนโดยประมาณ / 1,000 นาทีเสียง |
| :--- | :--- | :--- | :--- | :---: |
| **Zero-Cost Local / Edge** | `local_extractive` (\$0) | `Edge-TTS` (\$0) | Local / Free-tier VPS | **\$0.00** |
| **Cloud Production (Gemini + R2)** | `gemini-2.5-flash` (BYOK) | `Edge-TTS` | Cloud Run + Cloudflare R2 (1.5 GB) | **~\$0.45 – \$1.10** |

ตัวเลขแถว Cloud Production คิดเฉพาะตอนที่เครื่องทำงาน ไม่รวมค่าเปิดเครื่องทิ้งไว้ตลอดเดือน (ดูหัวข้อ Deploy ขึ้น Fly.io หรือ Cloud Run)

---

## API Endpoints หลัก

| Method | Path | คำอธิบาย |
| :--- | :--- | :--- |
| `GET` | `/health` · `/ready` · `/metrics` | Liveness, Readiness (DB/FFmpeg/Queue) และ Prometheus Metrics |
| `GET` | `/api/tts/engines` · `/api/voices` | รายชื่อ TTS Engines ที่เลือกได้ (Edge / Mock) และรายชื่อเสียง |
| `GET/POST/DELETE` | `/api/pronunciations` | จัดการพจนานุกรมคำอ่านเฉพาะทาง (Custom Pronunciation Dictionary) |
| `POST` | `/api/preprocess/preview` | ทดสอบ Thai Cleaner, Dictionary, Protected Spans และ Smart Chunker |
| `POST` | `/api/jobs/text` · `/api/jobs/pdf` | สร้างพอดแคสต์จากข้อความหรือไฟล์ PDF เดี่ยว (รองรับ OCR Fallback) |
| `POST` | `/api/jobs/multi-pdf` | อัปโหลด 2–5 ไฟล์ PDF เพื่อสร้างพอดแคสต์เปรียบเทียบ (Multi-Paper Synthesis) |
| `POST` | `/api/jobs/{id}/resynthesize` | แก้ไขสคริปต์แล้วสังเคราะห์เสียงใหม่ ค่าที่ไม่ได้ส่งมา เช่น ความเร็วและคำอ่าน จะใช้ตามตอนเดิม |
| `GET` | `/api/jobs/{id}/events` | Stream ความคืบหน้าแบบเรียลไทม์ (Server-Sent Events) |
| `GET` | `/api/jobs/{id}/audio` · `/script` | สตรีม/ดาวน์โหลด `.mp3` (ถ้าไฟล์อยู่บน S3 จะสตรีมผ่าน API ให้ กรอเสียงได้ตามปกติ) และสคริปต์ `.md`/`.json` |
| `GET` | `/api/rss/info` · `/api/rss.xml` · `/api/rss/{token}.xml` | Private RSS 2.0 + iTunes Podcast Feed สำหรับแอปพอดแคสต์บนมือถือ |

---

## การรันชุดทดสอบ (Automated Testing)

```powershell
# Backend: Lint + Unit/Regression/Integration Tests (Phase 1–4)
cd backend
.venv\Scripts\ruff.exe check app tests
.venv\Scripts\pytest.exe -v

# Frontend: TypeScript + Vitest + Production Build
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
