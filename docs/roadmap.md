# Roadmap — PodThai Studio

แผนพัฒนา 5 เฟสของ **Thai Study / Paper-to-Podcast Generator** เฟส 1 ถึง 4 เสร็จแล้ว ส่วนเฟส 5 เสร็จเฉพาะโค้ด ยังไม่ได้ deploy

คำศัพท์เฉพาะอ้างอิงจาก [GLOSSARY.md](../GLOSSARY.md) และการตัดสินใจด้านสถาปัตยกรรมอยู่ใน [docs/adr/](./adr/)

---

## เฟส 1: Core Pipeline, Web Studio & DevOps Foundation (✅ เสร็จ 2026-12-24)

**เป้าหมาย:** สร้างระบบแปลง PDF/ข้อความภาษาไทย–อังกฤษเป็นไฟล์พอดแคสต์ `.mp3` ที่ใช้งานได้จริงทันทีแบบ Zero-Friction พร้อมมาตรฐาน DevOps พื้นฐานครบชุด

**ส่งมอบแล้ว:**
- **PDF & Thai NLP Engine:** PyMuPDF extraction (แก้ปัญหาสระ/วรรณยุกต์ไทยหายจาก `sort=True`), ลบ Header/Footer/เลขหน้าซ้ำ, ซ่อม Thai PDF PUA glyphs (`\uf700–\uf71a`), Protected-Span smart chunker และ Thai TTS normalizer ([ADR 0002](./adr/0001-architecture-and-thai-pdf-decisions.md))
- **Script Generator:** รองรับ Solo & 2-Host, 3 สไตล์ (`conversational`, `academic`, `exam_prep`), 3 ระดับความยาว, Gemini & OpenAI-compatible BYOK + Smart Local Extractive fallback ([ADR 0003](./adr/0001-architecture-and-thai-pdf-decisions.md))
  - **ปรับ 2026-12-28:** เปลี่ยนโมเดลเริ่มต้นเป็น `gemini-3.5-flash-lite` และ `gpt-6-luna` เพราะ Google เลิก `gemini-2.5-flash` แล้ว และ OpenAI จะปิด `gpt-4o-mini` วันที่ 14 มกราคม 2027 พร้อมเลิกส่ง `temperature` ซึ่งโมเดลรุ่นใหม่อาจไม่รับ ทดสอบด้วย API จำลองเท่านั้น ยังไม่ได้ลองกับคีย์จริง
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
- **Object Storage & PostgreSQL Readiness:** เพิ่ม `backend/app/storage.py` รองรับ `LocalDiskStorage` และ `S3ObjectStorage` (MinIO / Cloudflare R2 / GCS S3-interop พร้อม Pure-Python AWS SigV4 และให้ API สตรีมเสียงจาก bucket ส่วนตัว) + DDL ของ PostgreSQL (แอปเริ่มใช้จริงในเฟส 5 งานที่ 2)
- **Full Observability Stack (`docker-compose.observability.yml`):** เพิ่ม `prometheus`, `grafana` (Auto-provisioned Dashboard `podthai-studio-dashboard.json` แสดง P95 Stage Latency, RTF P50/P95, Active Jobs, OCR Pages และ Fallbacks), `minio`, และ `postgres`
- **Load Testing & Cost Report (`loadtest/`):** สคริปต์ `k6-script.js`, `locustfile.py` และ `run_local_benchmark.py` — วัดผลจริงได้ **146.5 RPS** (`P95 = 155.71 ms`) และ **avg RTF = 0.233x** (14.7 audio-min/wall-min) พร้อมตารางต้นทุนใน `README.md`
- **Cloud IaC & Automated CI/CD:** Terraform Cloud Run + GCS (`infra/terraform/`), `backend/fly.toml`, VPS Caddy HTTPS (`infra/vps/Caddyfile`), อัปเกรด `.github/workflows/ci.yml` ด้วย Audio/RTF Regression Gate และเพิ่ม `.github/workflows/cd.yml` สำหรับ publish GHCR

---

## เฟส 4: Multi-Paper Study Companion & Podcast Distribution (✅ เสร็จ 2026-12-24)

**เป้าหมาย:** ต่อยอดจาก "เอกสารเดียวต่อตอน" เป็นเครื่องมือช่วยเรียนและทบทวนประจำวัน

**ส่งมอบแล้ว:**
- **Multi-PDF Comparative Synthesis (`POST /api/jobs/multi-pdf`):** อัปโหลด 2–5 ไฟล์ PDF พร้อมกันใน UI เพื่อสร้างพอดแคสต์เปรียบเทียบจุดเหมือน จุดต่าง และข้อสรุปร่วมในตอนเดียว
- **Active Recall Quiz Mode:** ปุ่มเปิด/ปิดใน Studio สร้างคำถามทบทวน 3 ข้อท้ายตอน (`turn_kind="recall_question"`) พร้อม **เว้นช่วงเงียบ 3.5 วินาที** ในไฟล์เสียงด้วย FFmpeg ก่อนเฉลย (`recall_answer`) และแสดง Badge ชัดเจนใน Transcript
- **Private RSS 2.0 + iTunes Feed (`rss_generator.py`):** Endpoints `/api/rss/info`, `/api/rss.xml` และ `/api/rss/{token}.xml` (รองรับ Token ป้องกันส่วนตัว) พร้อมปุ่มคัดลอกลิงก์ในแท็บ **คลัง & RSS Feed**

---

## เฟส 5: แยก API กับ Worker คนละเครื่อง และเตรียมเปิดสาธารณะ (โค้ดเสร็จ 2026-12-27, พักการ deploy)

**เป้าหมาย:** ให้ API กับ worker รันคนละเครื่องได้จริง มองเห็นปัญหาจาก Grafana และ alert และเปิดให้คนอื่นใช้ได้โดยไม่โดนส่งงานจนเครื่องไม่ไหว

**ส่งมอบแล้ว** (เหตุผลอยู่ใน [ADR 0005–0009](./adr/0005-phase-5-separate-machines-and-public-server.md) รายละเอียดอยู่ใน[แผนเฟส 5](./phase5-cloud-devops-plan.md)):
- **Metrics ของ worker:** worker ทุกตัวเปิด `/metrics` ที่พอร์ต 9100 และ Prometheus หาเจอเองเมื่อเพิ่มจำนวน
- **PostgreSQL:** ใช้เมื่อตั้ง `DATABASE_URL` ถ้าไม่ตั้งยังเป็น SQLite
- **ไม่แชร์ดิสก์:** PDF ส่งผ่าน S3 และถูกลบเมื่อเขียนสคริปต์เสร็จ
- **แยก `text-worker` กับ `audio-worker`:** เพิ่มจำนวนแยกกันได้ และลองเสียงใหม่ได้โดยไม่เรียก LLM ซ้ำ
- **Progress แบบสดและ alert:** ส่งผ่าน Redis Pub/Sub และมีกฎ alert 4 ข้อใน Prometheus
- **ชุดเปิดสาธารณะ:** จำกัดงานต่อ IP กับจำนวนหน้า PDF, `docker-compose.vps.yml` หลัง Caddy และ[คู่มือ Azure VM](./deploy-azure.md)

**ยังเหลือ:** deploy ขึ้น Azure VM จริง ซึ่งจะทำตอนใส่ผลงานในพอร์ต

---

## หลักฐานการตรวจสอบล่าสุด

- **Backend (2026-12-28):** `ruff check app tests` 0 errors · `pytest` **152/152 passed** (7 เคสรันกับ PostgreSQL 16 จริง และ 1 เคสกับ Redis 7 จริง)
- **Frontend (2026-12-28):** `tsc --noEmit` 0 errors · `vitest run` **17/17 passed** · `vite build` ผ่าน
- **Docker Compose (2026-12-27):** `docker compose config -q` และ `docker compose -f docker-compose.yml -f docker-compose.observability.yml config -q` ผ่านทั้งคู่
- **Docker จริง (2026-12-27):** build image ทั้งสามและรัน stack เต็มบน Docker Desktop ผ่านทุก service สร้างตอนด้วยเสียง Edge ยาว 188 วินาทีผ่าน Redis worker (RTF 0.053), เปรียบเทียบ 2 PDF, สังเคราะห์ใหม่, ฟัง เลื่อน ดาวน์โหลดผ่าน API, RSS token และลบไฟล์ใน MinIO ใช้ได้ bucket ไม่เปิดสาธารณะ งานที่ค้างอยู่ทำต่อจนเสร็จหลัง restart worker
- **Metrics ของ worker (2026-12-27, เฟส 5 งานที่ 1):** รัน worker 2 ตัวบน Docker, Prometheus เห็น `podthai-api` และ `podthai-worker` ทั้ง 2 ตัวเป็น `up` ส่ง 6 งานแล้ว Grafana นับครบ 6 (ตัวละ 3) และ P95 Stage Latency, RTF, TTS Chunks, Fallback กับ Job Submissions มีค่าจริงทุกแผง
- **PostgreSQL (2026-12-27, เฟส 5 งานที่ 2):** รัน stack เต็มบน Docker กับ worker 2 ตัวด้วยเสียง mock สร้าง 10 ตอน ข้อมูลอยู่ใน PostgreSQL ครบ ไฟล์เสียงอยู่ใน MinIO ครบ และไม่มีไฟล์ SQLite เกิดขึ้น หยุด PostgreSQL แล้ว `/ready` ตอบ 503 ใน 3 วินาที เปิดกลับมาแล้ว API ใช้ได้ต่อโดยไม่ต้อง restart
- **API กับ worker ไม่แชร์ดิสก์ (2026-12-27, เฟส 5 งานที่ 3):** รันบน Docker กับ worker 2 ตัวที่ไม่มี volume สร้างตอนจาก PDF เดียวและ 2 PDF ได้ครบทั้ง `.mp3`, `.md` และ `.json` คีย์ของผู้ใช้ไปถึง LLM (ตัวจำลอง) และไม่พบคีย์ใน Redis, MinIO หรือ log หยุด worker ระหว่างทำ 6 งานแล้วเสร็จครบทั้ง 6 เมื่อจบงานไม่มี PDF ค้างใน MinIO และไม่มีไฟล์ค้างบนดิสก์ของ API หรือ worker
- **แยก text-worker กับ audio-worker (2026-12-27, เฟส 5 งานที่ 4):** รัน stack เต็มบน Docker กับ worker อย่างละ 2 ตัวด้วยเสียง mock และ LLM จำลอง Prometheus เห็นครบ 4 ตัวเป็น `up` งานในคิวเสียงมีแค่เลขของตอน ไม่พบคีย์ของผู้ใช้ใน Redis หรือ log และสังเคราะห์ใหม่ได้ขณะปิด `text-worker` จำลองให้เสียงล้มเหลวครั้งแรกแล้วระบบลองใหม่จนเสร็จโดยเรียก LLM ครั้งเดียว ถ้าล้มเหลวครบ 3 ครั้งจึงขึ้นว่าล้มเหลว หยุด `audio-worker` หนึ่งตัวระหว่างทำ 6 งานแล้วเสร็จครบทั้ง 6 ส่วน core stack และ `arq app.worker.WorkerSettings` ตัวเดียวก็สร้างตอนและสังเคราะห์ใหม่ได้
- **Progress ผ่าน Redis Pub/Sub และ alert (2026-12-27, เฟส 5 งานที่ 5):** รัน stack เต็มบน Docker ด้วยเสียง mock เปิดดูงานเดียวกัน 5 จอผ่าน nginx ทุกจอได้ครบ 42 event หลัง Redis ได้รับไม่เกิน 2.3 ms และไม่มีการ poll ฐานข้อมูลระหว่างงาน (ทั้งงานมี query ดูความคืบหน้า 11 ครั้ง เป็นตอนเปิดจอ 10 ครั้ง) restart Redis แล้ว API ต่อกลับเองและ event กลับมาตามปกติ `arq app.worker.WorkerSettings` ตัวเดียวก็ได้ผลเท่ากัน Prometheus โหลดกฎครบ 4 ข้อ ปิด `audio-worker` แล้ว `TargetDown` ขึ้นใน 68 วินาทีและหายเมื่อเปิดกลับ ส่วนอีก 3 กฎทดสอบด้วย `promtool` เท่านั้น
- **อัปเดต API โดยไม่ restart หน้าเว็บ (2026-12-27):** nginx หา IP ของ `api` ใหม่ทุก 5 วินาที สร้าง container ของ API ใหม่จนได้ IP อื่น 2 ครั้ง หน้าเว็บกลับมาใช้ได้ทันที (config เดิมตอบ 502 ค้าง)
- **Image ของ MinIO:** `minio/minio` และ `minio/mc` ถูกถอดจาก Docker Hub แล้ว จึงใช้ fork ของ Pigsty (`pgsty/minio`, `pgsty/mc`) แทน รุ่นที่ยังใช้ชื่อ MinIO หยุดที่ 2026-08-04 ถ้าต้องการแพตช์ใหม่ให้ย้ายไป `pgsty/silo`
- **ชุด deploy บน VM (2026-12-27):** รัน `docker-compose.vps.yml` ในเครื่องแล้วทดสอบผ่าน Caddy จากสอง IP: งานที่ 11 ในชั่วโมงเดียวกันได้ 429 แม้ปลอม `X-Forwarded-For` โดยอีก IP ยังส่งงานได้, PDF 41 หน้าได้ 413, `/metrics` ต้องใส่รหัส, progress มาแบบสด และระบบกลับมาเองเมื่อ API เปิดก่อนฐานข้อมูล ยังไม่ได้ลองบน Azure จริง
- **k6 บน stack เต็ม (2026-12-27):** 25 ผู้ใช้พร้อมกันผ่าน nginx 3,714 คำขอ ล้มเหลว 0 (P95 10.57 ms) ส่งงาน 344 ตอนด้วยเสียง mock เสร็จครบ และเพิ่ม `audio-worker` จาก 1 เป็น 2 และ 4 ตัว ทำได้ 80, 151 และ 215 ตอนต่อนาที ไม่มี alert ขึ้นระหว่างทดสอบ รายละเอียดอยู่ใน [README](../README.md)
- **Load Benchmark (2026-12-24):** `loadtest/run_local_benchmark.py` วัดได้ **146.5 RPS (P95 155.71 ms)** และ **8 concurrent jobs avg RTF = 0.233x**
- **Cloud Deploy:** เลือก Azure for Students แล้ว แต่พักไว้จนกว่าจะใส่ผลงานในพอร์ต เพื่อไม่ให้เครดิตฟรีหมดก่อน โค้ดและ[คู่มือ](./deploy-azure.md)พร้อมแล้ว
