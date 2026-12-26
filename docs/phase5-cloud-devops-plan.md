# แผนต่อยอดเฟส 5: ปิดจบสถาปัตยกรรม Cloud & DevOps เต็มระบบ (PodThai Studio)

เอกสารนี้วางแผนงานต่อยอดสำหรับ `thai-paper-podcast` เพื่อปิดช่องว่างทางวิศวกรรมระหว่างสถานะปัจจุบัน (จบเฟส 1 ถึง 4) กับสเปก `Thai Lecture-to-Podcast Cloud Platform` เวอร์ชัน DevOps เต็มระบบ สำหรับใช้ส่งงานวิชา `Practical DevOps and Cloud Engineering`, Deploy ใช้งานจริงบน Cloud และเป็นผลงานหลักใน Portfolio

อ้างอิงโครงสร้างเดิมใน [AGENTS.md](../AGENTS.md), [docs/roadmap.md](./roadmap.md) และ [docs/project-context.md](./project-context.md)

## 1. ผลตรวจช่องว่างจริงจากโค้ดปัจจุบัน (Codebase Gap Audit)

โครงสร้างพื้นฐานอย่าง Docker Compose, Redis/ARQ, S3 SigV4 Storage, Prometheus/Grafana, Terraform และ GitHub Actions มีอยู่แล้ว แต่เมื่อไล่ดูโค้ดระดับโปรเซสพบช่องว่าง 6 จุดที่ส่งผลเมื่อรันแบบ Multi-Container หรือแยกเครื่องบน Cloud จริง

| ลำดับ | ความสำคัญ | ช่องว่างที่พบในโค้ดปัจจุบัน | ตำแหน่งไฟล์ที่เกี่ยวข้อง | ผลกระทบเมื่อรันแบบ Distributed / Cloud |
| :---: | :---: | :--- | :--- | :--- |
| 1 | P0 | Prometheus เก็บ Metrics จาก `api:8000` เท่านั้น แต่ Pipeline metrics ถูกนับอยู่ในโปรเซส `worker` | `backend/app/worker.py`, `backend/app/metrics.py`, `monitoring/prometheus/prometheus.yml` | เมื่อใช้ `QUEUE_BACKEND=redis` กราฟ RTF, Stage Latency, Active Jobs และ Fallback ใน Grafana จะเป็น 0 |
| 2 | P0 | `DATABASE_URL` และ `infra/postgres/init.sql` มีไว้แล้ว แต่ `JobStore` ยังใช้ `aiosqlite` อย่างเดียว | `backend/app/database.py`, `backend/app/config.py`, `docker-compose.observability.yml` | รัน `api` กับ `worker` แยกเครื่องบน Cloud ไม่ได้ และ SQLite เสี่ยง lock เมื่อเพิ่มจำนวน worker |
| 3 | P1 | ไฟล์ PDF ที่อัปโหลดและไฟล์ `script.md`/`script.json` อ้างอิง path บนดิสก์เครื่อง API โดยตรง | `backend/app/main.py`, `backend/app/storage.py`, `backend/app/services/pipeline.py` | ถ้า API และ Worker อยู่คนละโหนดโดยไม่มี shared volume งาน PDF จะหาไฟล์ไม่เจอและโหลดสคริปต์ไม่ได้ (404) |
| 4 | P1 | ใช้ ARQ Worker ตัวเดียวรันทั้งขั้น Text/LLM และขั้น Audio/TTS/FFmpeg | `backend/app/worker.py`, `backend/app/queue.py`, `docker-compose.yml` | scale งาน I/O (PDF/OCR/LLM) แยกจากงานหนัก (TTS/FFmpeg) ไม่ได้ และถ้า TTS พังต้องเริ่มสร้างสคริปต์ใหม่ |
| 5 | P1 | SSE `/api/jobs/{id}/events` แจ้งเตือนผ่าน RAM ของโปรเซสเดียว ทำให้โหมด Redis ต้องตกไป poll ฐานข้อมูลทุก 0.6 วินาที และยังไม่มี Alert Rules | `backend/app/main.py`, `backend/app/database.py`, `monitoring/prometheus/` | เพิ่ม query ไปยังฐานข้อมูลโดยไม่จำเป็นเมื่อมีผู้ใช้ดูหน้าจอพร้อมกันหลายคน และไม่มีการแจ้งเตือนเมื่อระบบช้าหรือพัง |
| 6 | P0 | ยังไม่ได้รันทดสอบ Observability Stack บน Docker จริง, ยังไม่ได้ Deploy ขึ้น Public Cloud URL และยังไม่มี Rate Limit สำหรับ Public Demo | `infra/terraform/main.tf`, `fly.toml`, `infra/vps/Caddyfile`, `README.md` | ขาด Live URL และภาพหลักฐาน Grafana/Load Test จริงสำหรับนำเสนอและใส่ Portfolio |

## 2. รายละเอียดงานต่อยอดทั้ง 6 หัวข้อ

### งานที่ 1 (P0): เปิด Worker Metrics Endpoint ให้ Prometheus เก็บข้อมูลครบทุกโปรเซส

ปัญหา: ในโหมด `QUEUE_BACKEND=redis` คอนเทนเนอร์ `api` ทำหน้าที่แค่รับ HTTP Request แล้วส่งงานเข้า Redis ส่วนการประมวลผลจริงที่อัปเดต `STAGE_LATENCY_SECONDS`, `AUDIO_RTF`, `JOBS_COMPLETED`, `ACTIVE_JOBS`, `LLM_FALLBACKS`, `TTS_FALLBACKS` และ `OCR_PAGES_PROCESSED` ทำงานอยู่ในคอนเทนเนอร์ `worker` ซึ่งไม่ได้เปิดพอร์ต `/metrics`

แนวทางแก้ไข:
1. ใน `backend/app/worker.py` ฟังก์ชัน `startup(ctx)` เรียก `prometheus_client.start_http_server(port)` โดยรับพอร์ตจาก environment variable `WORKER_METRICS_PORT` (ค่าเริ่มต้น `9100`, ตั้งเป็น `0` เพื่อปิดตอนรัน unit test)
2. ใน `docker-compose.yml` เพิ่ม `expose: ["9100"]` ให้ service `worker` (หรือ `text-worker` และ `audio-worker` หลังทำข้อ 4)
3. ใน `monitoring/prometheus/prometheus.yml` เพิ่ม scrape job สำหรับ worker เช่น `targets: ["worker:9100"]`
4. ตรวจสอบ PromQL ใน `monitoring/grafana/provisioning/dashboards/podthai-studio-dashboard.json` ให้ใช้ `sum(...)` หรือ `sum by (stage) (...)` แทนการอ้าง instance เดียว เพื่อให้รวมค่าจากทุก worker replica ได้ถูกต้อง

เกณฑ์ตรวจสอบ:
- สั่งสร้างงาน 1 ตอนผ่าน Docker Compose แล้วเปิด `http://localhost:9090/targets` ต้องเห็นทั้ง `podthai-api` และ `podthai-worker` สถานะ `UP`
- เปิด Grafana ที่ `http://localhost:3000` กราฟ P95 Stage Latency, RTF และ Jobs Completed ต้องมีข้อมูลจริงขึ้นทันที

### งานที่ 2 (P0): รองรับ PostgreSQL จริงใน `backend/app/database.py`

ปัญหา: `docker-compose.observability.yml` สตาร์ต `postgres:16-alpine` และส่ง `DATABASE_URL` เข้า container แล้ว แต่ `JobStore` ยังเปิดไฟล์ SQLite อย่างเดียว

แนวทางแก้ไข:
1. เพิ่ม dependency `asyncpg` ใน `backend/pyproject.toml`
2. แยกโครงสร้างใน `backend/app/database.py` (หรือแตกเป็น `database_pg.py` หากไฟล์เกิน 350 บรรทัดตามกฎใน `AGENTS.md`) โดยกำหนด interface กลาง (`JobStoreProtocol`) ที่รองรับเมธอดเดิมทั้งหมด: `init`, `ping`, `create_job`, `update_progress`, `get_job`, `get_job_progress`, `get_audio_ref`, `list_jobs`, `list_completed_jobs`, `delete_job` และ CRUD ของ `pronunciation_rules`
3. สร้าง `PostgresJobStore` ที่ใช้ connection pool ของ `asyncpg` และสคีมาตรงกับ `infra/postgres/init.sql` (คอลัมน์ JSON ใช้ `JSONB`, timestamp ใช้ `TIMESTAMPTZ`)
4. เพิ่ม factory `create_job_store(settings)`:
   - ถ้า `settings.database_url` ขึ้นต้นด้วย `postgresql://` หรือ `postgres://` ให้ใช้ `PostgresJobStore`
   - ถ้าว่างให้ใช้ `SQLiteJobStore` (WAL mode) ตามเดิม เพื่อให้ local dev และ CI รันได้โดยไม่ต้องเปิด Postgres
5. อัปเดต `main.py` lifespan และ `worker.py` startup/shutdown ให้เรียก `create_job_store(settings)` และปิด pool อย่างเรียบร้อยตอน shutdown

เกณฑ์ตรวจสอบ:
- `pytest` เดิมทุกเคส (82 เคส ณ 2026-12-26) ต้องผ่านด้วย SQLite โดยไม่ต้องแก้ test เดิม
- เพิ่ม integration test สำหรับ `PostgresJobStore` (รันกับ Postgres container ใน Docker หรือ GitHub Actions service container)
- ทดสอบ `GET /ready` ในโหมด observability stack ต้องเช็กการเชื่อมต่อ PostgreSQL จริง

### งานที่ 3 (P1): ตัดการพึ่งพา Shared Local Disk (Stateless API & Worker)

ปัญหา: ใน `backend/app/main.py` endpoints `/api/jobs/pdf` และ `/api/jobs/multi-pdf` เขียนไฟล์ลง `cfg.jobs_dir / job_id / source.pdf` แล้วส่ง local path เข้าคิว ส่วน `GET /api/jobs/{id}/script` อ่านไฟล์ `script.md` หรือ `script.json` จากดิสก์เครื่อง API โดยตรง ซึ่งจะพังเมื่อ deploy แยก container บน Cloud

แนวทางแก้ไข:
1. ขยาย `AudioStorage` ใน `backend/app/storage.py` (หรือเปลี่ยนชื่อเป็น `ObjectStorage` โดยคง alias เดิมไว้) เพิ่มเมธอดสำหรับไฟล์ต้นฉบับ:
   - `store_input_file(job_id: str, filename: str, data: bytes) -> str` (คืน local path ในโหมด `local` หรือ `s3://{bucket}/inputs/{job_id}/{filename}` ในโหมด `s3`)
   - `fetch_input_bytes(stored_ref: str) -> bytes` (อ่านจากดิสก์หรือทำ SigV4 `GET` จาก S3/MinIO/R2)
   - `delete_job_objects(job_id: str) -> None` สำหรับลบไฟล์ตอนเรียก `DELETE /api/jobs/{id}`
2. อัปเดต `pdf_extractor` และ `pipeline.py` ให้รับ input ref แทนการบังคับเป็น `Path` บนดิสก์ เพื่อให้ worker ดึง PDF จาก S3/MinIO มาประมวลผลในโฟลเดอร์ชั่วคราว (`tempfile.TemporaryDirectory`) แล้วลบทิ้งเมื่อจบงาน
3. อัปเดต `GET /api/jobs/{job_id}/script` ใน `backend/app/main.py` ให้ render เนื้อหา `.md` หรือ `.json` จาก `job.script_turns` ในฐานข้อมูลโดยตรงเมื่อไม่พบไฟล์บนดิสก์ (ใช้ฟังก์ชันจัดรูปเดียวกับ `_write_script_artifacts` ใน `pipeline.py`)

เกณฑ์ตรวจสอบ:
- รัน `api` และ `worker` โดยไม่แชร์ volume `podcast_data` ร่วมกัน (ใช้ `STORAGE_BACKEND=s3` กับ MinIO และ PostgreSQL) อัปโหลด PDF เดี่ยวและ Multi-PDF ต้องสร้างเสียงและดาวน์โหลดทั้ง `.mp3`, `.md`, `.json` ได้ครบ

### งานที่ 4 (P1): แยก `text-worker` และ `audio-worker` ด้วย Queue Chaining

ปัญหา: สเปกข้อ 6 แยกบทบาทระหว่าง Text/Script Worker (PDF Parsing + OCR + Thai Text Normalization + LLM Script) กับ Audio Worker (TTS + FFmpeg + Object Storage) เพื่อแยกการจัดการทรัพยากรและการ retry

สถาปัตยกรรมเป้าหมาย:

```mermaid
flowchart LR
    API["FastAPI Gateway"] -->|enqueue| Q1["Redis Queue: podthai:text"]
    Q1 --> W1["text-worker (PDF/OCR + Thai NLP + LLM)"]
    W1 -->|save script_turns in DB| DB["PostgreSQL / SQLite"]
    W1 -->|enqueue audio job| Q2["Redis Queue: podthai:audio"]
    Q2 --> W2["audio-worker (Edge-TTS + FFmpeg)"]
    W2 -->|upload .mp3| S3["MinIO / R2 / GCS"]
    W2 -->|update status + pubsub| DB
```

แนวทางแก้ไข:
1. แยก `run_podcast_pipeline` ใน `backend/app/services/pipeline.py` ออกเป็น 2 ขั้นที่เรียกแยกกันได้:
   - `run_text_stage(...)`: ทำ Extract/OCR, Thai Clean + Pronunciation Dictionary, Script Generation แล้วบันทึก `preprocess_summary`, `preprocess_chunks`, `script_turns` และ metadata ลง DB
   - `run_audio_stage(...)`: อ่าน `script_turns` จาก DB (หรือรับจาก parameter ในโหมด local), รัน `_synthesize_and_stitch`, อัปโหลด `.mp3` และปิดงานเป็น `COMPLETED`
2. ใน `backend/app/worker.py` แยกคลาส ARQ Worker ออกเป็น 2 คลาส:
   - `TextWorkerSettings` (`queue_name = "podthai:text"`, `functions = [arq_run_text_stage]`, `max_jobs = 4`)
   - `AudioWorkerSettings` (`queue_name = "podthai:audio"`, `functions = [arq_run_audio_stage, arq_run_resynthesize]`, `max_jobs = 2`, ตั้ง `max_tries = 3` เฉพาะงานเสียง)
   - คง `WorkerSettings` เดิมไว้เป็น fallback หรือรวมฟังก์ชันสำหรับโหมด single-worker หากต้องการประหยัด container ตอน deploy สเปกเล็ก
3. ความปลอดภัยของ BYOK key: ส่ง `llm_api_key` เข้าเฉพาะ `podthai:text` เท่านั้น เมื่อ `text-worker` สร้างสคริปต์เสร็จแล้วจะส่งต่อเข้า `podthai:audio` โดยไม่มี API key ติดไป และห้าม log หรือเก็บลง DB เด็ดขาด (ตาม Essential Invariant ข้อ 3)
4. ใน `docker-compose.yml` แยก service `worker` เป็น `text-worker` (`arq app.worker.TextWorkerSettings`) และ `audio-worker` (`arq app.worker.AudioWorkerSettings`) พร้อมพอร์ต metrics แยกกัน
5. คง `QUEUE_BACKEND=local` ให้รันต่อกัน 2 ขั้นในโปรเซสเดียวเหมือนเดิม เพื่อให้ local dev และ CI รันได้โดยไม่ต้องเปิด Redis

เกณฑ์ตรวจสอบ:
- สั่งสร้างงานผ่าน Redis ต้องเห็น `text-worker` ทำงานจบขั้น scripting แล้วส่งต่อให้ `audio-worker` ทำต่อจนเสร็จ
- สั่ง Resynthesize จากหน้า UI ต้องเข้า `podthai:audio` โดยตรงโดยไม่ผ่าน `text-worker`
- ทดสอบจำลอง TTS ล้มเหลวชั่วคราวแล้ว retry ต้องรันซ้ำเฉพาะขั้น audio โดยไม่เรียก LLM ซ้ำ

### งานที่ 5 (P1): Redis Pub/Sub สำหรับ SSE และ Prometheus Alert Rules

ปัญหา: เมื่อรันแยก container ปัจจุบัน `main.py` ต้องรอ timeout 0.6 วินาทีแล้วค่อย query ฐานข้อมูลซ้ำเพื่ออัปเดตหน้า PipelineStepper และยังไม่มีกฎ Alert สำหรับตรวจจับความผิดปกติ

แนวทางแก้ไข:
1. เพิ่ม event publisher/subscriber แบบบาง (lightweight wrapper) ใน `backend/app/queue.py` หรือโมดูลใหม่ `backend/app/events.py`:
   - โหมด `local`: ใช้ `asyncio.Queue` ใน RAM เหมือนเดิม
   - โหมด `redis`: worker `PUBLISH` JSON payload ไปยัง channel `podthai:events:{job_id}` ทุกครั้งที่ `update_progress` ทำงาน และ SSE endpoint ใน `main.py` ทำ `SUBSCRIBE` เพื่อรับข้อความแบบ real-time โดยมี DB check เป็น fallback ตอนเชื่อมต่อครั้งแรก
2. เพิ่มไฟล์ `monitoring/prometheus/alerts.yml` และผูก `rule_files` ใน `prometheus.yml` ตัวอย่างกฎ alert ที่สื่อถึงงาน AI จริง:
   - `HighAudioRTF`: `histogram_quantile(0.95, rate(podcast_audio_rtf_bucket[10m])) > 1.2` ต่อเนื่อง 5 นาที
   - `HighJobFailureRate`: อัตราส่วน `failed / total > 0.2` ในช่วง 10 นาที
   - `WorkerMetricsDown`: `up{job=~"podthai-.*worker"} == 0` ต่อเนื่อง 1 นาที
   - `TTSFallbackSpike`: `increase(podcast_tts_fallbacks_total[15m]) > 5`

เกณฑ์ตรวจสอบ:
- เปิดดูหน้า PipelineStepper ในโหมด Docker Compose Redis ต้องเห็น progress เปลี่ยนแบบทันทีโดยไม่มี delay จาก polling
- เปิด `http://localhost:9090/alerts` ต้องเห็นกฎ Alert โหลดขึ้นมาครบโดยไม่มี syntax error

### งานที่ 6 (P0): ปิดงาน Production Deployment, Rate Limit และหลักฐาน Portfolio

ก่อนเปิด Public Demo บน Cloud ควรเพิ่มเกราะป้องกันพื้นฐานและเตรียมการ Deploy ให้รันได้จริง

1. **Public Demo Protection (กันคนยิงงานถล่มและคุมงบ Cloud):**
   - เพิ่ม IP rate limiting แบบเบาบน endpoint `POST /api/jobs/*` (เช่น 10 งานต่อชั่วโมงต่อ IP ด้วย Redis sliding window หรือ in-memory fallback)
   - จำกัดความยาวไฟล์หรือจำนวนหน้าสำหรับ Public Demo ผ่าน env var (เช่น `MAX_PDF_PAGES=40`) เพื่อไม่ให้ worker ค้างนานเกินงบ RAM
2. **แก้จุดค้างในไฟล์ Deploy (`infra/` และ `fly.toml`):**
   - `infra/terraform/main.tf`:
     - แก้ไข `podthai_frontend` ให้รับ URL ของ `podthai_api` ผ่าน env var และให้ `frontend/Dockerfile` (Nginx) ใช้ `envsubst` แทนที่ `proxy_pass` แบบ dynamic แทนการ hardcode `http://api:8000`
     - ผูก Secret Manager สำหรับ `S3_ACCESS_KEY_ID` และ `S3_SECRET_ACCESS_KEY` (GCS HMAC keys) หรือเพิ่ม Cloud Run job/worker แยก
   - `fly.toml` (เส้นทางที่เร็วและถูกที่สุดสำหรับเดโมเดี่ยว):
     - เพิ่ม `[processes]` สำหรับ `app` กับ `worker` หรือ deploy คู่กับ Upstash Redis (free tier) + Cloudflare R2 (free 10 GB) + Neon PostgreSQL (free tier)
   - `infra/vps/Caddyfile` (เส้นทางที่โชว์ DevOps Stack ครบที่สุดในเครื่องเดียว):
     - รัน `docker compose -f docker-compose.yml -f docker-compose.observability.yml up -d` บน VPS (2 vCPU / 4 GB RAM) แล้วให้ Caddy ทำ Auto-HTTPS ทั้งหน้าเว็บหลักและ Grafana (ป้องกัน Grafana ด้วยรหัสผ่าน)
3. **รันทดสอบจริงและเก็บหลักฐานใส่ `README.md`:**
   - เปิด Docker Desktop แล้วรัน `docker compose -f docker-compose.yml -f docker-compose.observability.yml up --build`
   - ยิง `k6 run loadtest/k6-script.js` หรือ `locust -f loadtest/locustfile.py` ใส่ระบบ Docker จริง
   - บันทึกภาพหน้าจอเก็บไว้ใน `docs/assets/`:
     - Grafana Dashboard ขณะมีโหลดจริง (เห็นกราฟ P95 Latency, RTF, Active Jobs, Fallback)
     - MinIO Console ที่แสดงไฟล์ `.mp3` ถูกอัปโหลดจริง
     - GitHub Actions CI/CD ที่ผ่านสีเขียวครบทุก job
   - ใส่ Live Demo URL และอัปเดตตารางผล Load Test แบบ Docker/Cloud ใน `README.md`

## 3. แผนการทำงานแบ่งเป็น 3 รอบ (Execution Roadmap)

เพื่อให้แก้โค้ดได้ทีละส่วนและทดสอบได้ตลอดโดยไม่ทำของเดิมพัง แนะนำให้แบ่งทำเป็น 3 รอบ:

### รอบที่ 1: ทำให้ Multi-Container Observability และ PostgreSQL ทำงานจริง (1 ถึง 2 วัน)
- [ ] ทำ **งานที่ 1**: เปิด Worker metrics `:9100` และเพิ่ม target ใน `prometheus.yml`
- [ ] ทำ **งานที่ 2**: เพิ่ม `PostgresJobStore` (`asyncpg`) พร้อม factory สลับ SQLite/Postgres
- [ ] เปิด Docker Desktop รัน `docker compose -f docker-compose.yml -f docker-compose.observability.yml up --build`
- [ ] ทดสอบสร้างงาน 2 ถึง 3 ตอน ตรวจสอบว่าข้อมูลลง PostgreSQL, ไฟล์ลง MinIO และกราฟขึ้นจริงใน Grafana

### รอบที่ 2: แยก Text/Audio Workers, Stateless Storage และ Real-time SSE (2 ถึง 3 วัน)
- [ ] ทำ **งานที่ 3**: เก็บ input PDF ลง S3/MinIO และให้ `/api/jobs/{id}/script` สร้างไฟล์จาก DB ได้
- [ ] ทำ **งานที่ 4**: แยก `text-worker` กับ `audio-worker` และแยกคิว `podthai:text` / `podthai:audio`
- [ ] ทำ **งานที่ 5**: เพิ่ม Redis Pub/Sub สำหรับ SSE และเพิ่ม `monitoring/prometheus/alerts.yml`
- [ ] เพิ่ม unit/integration tests ครอบคลุมทุกส่วนที่แก้ และรัน `k6` ทดสอบโหลดบน Docker stack

### รอบที่ 3: Cloud Deploy, ป้องกัน Public Demo และสรุปหลักฐาน Portfolio (1 ถึง 2 วัน)
- [ ] ทำ **งานที่ 6**: เพิ่ม Rate Limiting + แก้ Nginx dynamic upstream / Terraform secrets
- [ ] Deploy ขึ้น Cloud จริง (เลือก 1 เส้นทางหลัก เช่น VPS + Docker Compose + Caddy หรือ Fly.io + Neon + Upstash + R2 หรือ GCP Cloud Run)
- [ ] ถ่ายภาพหลักฐาน Grafana, MinIO, Architecture และอัปเดต `README.md` + `docs/roadmap.md`

## 4. แนวทางต่อยอดหลังปิดเฟส 5 (เชื่อมข้ามโปรเจกต์)

หากโปรเจกต์ถัดไปคือ **VoiceEval CI** (ระบบ Automated Testing & Red-Teaming สำหรับโมเดลเสียงและ TTS ภาษาไทย) สามารถนำ `thai-paper-podcast` มาเป็นระบบทดสอบจริงได้ทันที:
1. ใช้ endpoint `POST /api/preprocess/preview` เป็นเป้าหมายทดสอบ Thai Speech Fuzzing Suite (บ้านเลขที่, คำย่อ, หน่วยเงิน, สูตร, ไทยปนอังกฤษ)
2. เทียบผลสังเคราะห์เสียงระหว่าง `Edge-TTS` กับ `VoiceStudio (VoxCPM2)` บนสคริปต์ชุดเดียวกัน (ทำบนเครื่องที่มี VoiceStudio โดยเรียกผ่าน API เพราะไม่ได้อยู่ในเมนู Studio แล้ว) วัดค่า `RTF`, `CER/WER` (ผ่าน Whisper), `SIM` และตรวจเสียงแตก/เงียบ
3. ผูกผลจาก VoiceEval CI เป็น GitHub Actions PR comment เพื่อให้เห็นทั้งระบบแอปพลิเคชันจริง (PodThai Studio) และระบบทดสอบ AI CI/CD (VoiceEval CI) ทำงานร่วมกัน

## 5. ข้อกำหนดและคำสั่งตรวจสอบก่อนปิดงานทุกรอบ

ทุกครั้งที่แก้ไขโค้ดตามแผนนี้ ต้องคง **Essential Invariants 6 ข้อ** ใน [AGENTS.md](../AGENTS.md) ไว้ทั้งหมด โดยเฉพาะ:
- ห้ามใส่ `sort=True` ใน PyMuPDF extraction
- ห้ามบันทึก `llm_api_key` ลง DB, logs หรือส่งข้ามไป `audio-worker`
- โหมด `QUEUE_BACKEND=local`, `STORAGE_BACKEND=local`, SQLite และ `TTS_ENGINE=mock` ต้องยังทำงานและผ่าน CI แบบออฟไลน์ได้ 100%

ชุดคำสั่งตรวจสอบมาตรฐาน:

```powershell
# Backend lint + tests
cd backend
.venv\Scripts\ruff.exe check app tests
.venv\Scripts\pytest.exe -v

# Frontend typecheck + tests + build
cd ..\frontend
npm run typecheck
npm test
npm run build

# Docker Compose validation (core + observability)
cd ..
docker compose config -q
docker compose -f docker-compose.yml -f docker-compose.observability.yml config -q
```
