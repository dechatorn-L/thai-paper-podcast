# แผนต่อยอดเฟส 5: ปิดจบสถาปัตยกรรม Cloud & DevOps เต็มระบบ (PodThai Studio)

เอกสารนี้วางแผนงานต่อยอดสำหรับ `thai-paper-podcast` เพื่อปิดช่องว่างทางวิศวกรรมระหว่างสถานะปัจจุบัน (จบเฟส 1 ถึง 4) กับสเปก `Thai Lecture-to-Podcast Cloud Platform` เวอร์ชัน DevOps เต็มระบบ สำหรับใช้ส่งงานวิชา `Practical DevOps and Cloud Engineering`, Deploy ใช้งานจริงบน Cloud และเป็นผลงานหลักใน Portfolio

อ้างอิงโครงสร้างเดิมใน [AGENTS.md](../AGENTS.md), [docs/roadmap.md](./roadmap.md) และ [docs/project-context.md](./project-context.md)

## 1. ผลตรวจช่องว่างจริงจากโค้ดปัจจุบัน (Codebase Gap Audit)

โครงสร้างพื้นฐานอย่าง Docker Compose, Redis/ARQ, S3 SigV4 Storage, Prometheus/Grafana, Terraform และ GitHub Actions มีอยู่แล้ว แต่เมื่อไล่ดูโค้ดระดับโปรเซสพบช่องว่าง 6 จุดที่ส่งผลเมื่อรันแบบ Multi-Container หรือแยกเครื่องบน Cloud จริง

| ลำดับ | ความสำคัญ | ช่องว่างที่พบในโค้ดปัจจุบัน | ตำแหน่งไฟล์ที่เกี่ยวข้อง | ผลกระทบเมื่อรันแบบ Distributed / Cloud |
| :---: | :---: | :--- | :--- | :--- |
| 1 | P0 (✅ เสร็จ 2026-12-27) | เดิม Prometheus เก็บ Metrics จาก `api:8000` เท่านั้น แต่ Pipeline metrics ถูกนับอยู่ในโปรเซส `worker` | `backend/app/worker.py`, `backend/app/metrics.py`, `monitoring/prometheus/prometheus.yml` | เมื่อใช้ `QUEUE_BACKEND=redis` กราฟ RTF, Stage Latency, Active Jobs และ Fallback ใน Grafana จะเป็น 0 |
| 2 | P0 (✅ เสร็จ 2026-12-27) | เดิม `DATABASE_URL` และไฟล์ DDL ของ PostgreSQL มีไว้แล้ว แต่ `JobStore` ใช้ `aiosqlite` อย่างเดียว | `backend/app/database.py`, `backend/app/database_pg.py`, `backend/app/config.py`, `docker-compose.observability.yml` | รัน `api` กับ `worker` แยกเครื่องบน Cloud ไม่ได้ และ SQLite เสี่ยง lock เมื่อเพิ่มจำนวน worker |
| 3 | P1 (✅ เสร็จ 2026-12-27) | เดิมไฟล์ PDF ที่อัปโหลดและไฟล์ `script.md`/`script.json` อ้างอิง path บนดิสก์เครื่อง API โดยตรง | `backend/app/main.py`, `backend/app/storage.py`, `backend/app/services/pipeline.py` | ถ้า API และ Worker อยู่คนละโหนดโดยไม่มี shared volume งาน PDF จะหาไฟล์ไม่เจอและโหลดสคริปต์ไม่ได้ (404) |
| 4 | P1 (✅ เสร็จ 2026-12-27) | เดิมใช้ ARQ Worker ตัวเดียวรันทั้งขั้น Text/LLM และขั้น Audio/TTS/FFmpeg | `backend/app/worker.py`, `backend/app/queue.py`, `backend/app/services/text_stage.py`, `backend/app/services/pipeline.py`, `docker-compose.yml` | scale งาน I/O (PDF/OCR/LLM) แยกจากงานหนัก (TTS/FFmpeg) ไม่ได้ และถ้า TTS พังต้องเริ่มสร้างสคริปต์ใหม่ |
| 5 | P1 (✅ เสร็จ 2026-12-27) | เดิม SSE `/api/jobs/{id}/events` แจ้งเตือนผ่าน RAM ของโปรเซสเดียว ทำให้โหมด Redis ต้องตกไป poll ฐานข้อมูลทุก 0.6 วินาที และยังไม่มี Alert Rules | `backend/app/main.py`, `backend/app/database.py`, `monitoring/prometheus/` | เพิ่ม query ไปยังฐานข้อมูลโดยไม่จำเป็นเมื่อมีผู้ใช้ดูหน้าจอพร้อมกันหลายคน และไม่มีการแจ้งเตือนเมื่อระบบช้าหรือพัง |
| 6 | P0 (โค้ดเสร็จ 2026-12-27, ยังไม่ deploy) | Observability Stack รันบน Docker จริงแล้ว (2026-12-27) และจำกัดงานต่อ IP แล้ว แต่ยังไม่ได้ Deploy ขึ้น Public Cloud URL | `infra/terraform/main.tf`, `backend/fly.toml`, `infra/vps/Caddyfile`, `README.md` | ขาด Live URL และภาพหลักฐาน Grafana/Load Test จริงสำหรับนำเสนอและใส่ Portfolio |

## 2. รายละเอียดงานต่อยอดทั้ง 6 หัวข้อ

### งานที่ 1 (P0): เปิด Worker Metrics Endpoint ให้ Prometheus เก็บข้อมูลครบทุกโปรเซส

สถานะ: ✅ เสร็จ 2026-12-27 และผ่านเกณฑ์ตรวจสอบบน Docker จริงด้วย worker 2 ตัว มี 3 จุดที่ต่างจากแผนด้านล่าง:
- Prometheus หา worker ผ่าน DNS (`dns_sd_configs`) แทน `targets: ["worker:9100"]` เพราะแบบเดิมเห็น replica ได้ทีละตัวเมื่อใช้ `--scale worker=2`
- `metrics.py` สร้างทุก series ให้เริ่มที่ 0 ตั้งแต่เปิดโปรเซส ไม่อย่างนั้น `rate()` จะมองไม่เห็นงานแรกของแต่ละ label
- ถ้าพอร์ต 9100 ไม่ว่าง worker จะเขียน warning แล้วทำงานต่อโดยไม่มี metrics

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

สถานะ: ✅ เสร็จ 2026-12-27 และผ่านเกณฑ์ตรวจสอบบน Docker จริงด้วย worker 2 ตัว มี 4 จุดที่ต่างจากแผนด้านล่าง:
- ไม่มี `JobStoreProtocol` เพราะทั้งสองฐานข้อมูลใช้ query ชุดเดียวกัน `PostgresJobStore` (`database_pg.py`) จึงสืบทอด `JobStore` และเขียนใหม่เฉพาะส่วนเชื่อมต่อ
- `infra/postgres/init.sql` ย้ายไปเป็น `backend/app/schema_pg.sql` และแอปสร้างตารางเองตอนเปิด เพราะ PostgreSQL บน Cloud ไม่มีใครรันไฟล์นี้ให้
- ตัดอักขระ NUL ออกก่อนบันทึก เพราะ PDF บางไฟล์มีอักขระนี้และ PostgreSQL ไม่รับ
- ทุก query จำกัดเวลา 10 วินาที รวมถึงตอนคืน connection ถ้าเครือข่ายค้าง `/ready` จะตอบ 503 ใน 3 วินาที และ pool ไม่เต็มค้าง

ยังไม่มีเครื่องมือย้ายข้อมูลจาก SQLite เดิมไป PostgreSQL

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
- `pytest` เดิมทุกเคส (117 เคส ณ 2026-12-27) ต้องผ่านด้วย SQLite โดยไม่ต้องแก้ test เดิม
- เพิ่ม integration test สำหรับ `PostgresJobStore` (รันกับ Postgres container ใน Docker หรือ GitHub Actions service container)
- ทดสอบ `GET /ready` ในโหมด observability stack ต้องเช็กการเชื่อมต่อ PostgreSQL จริง

### งานที่ 3 (P1): ตัดการพึ่งพา Shared Local Disk (Stateless API & Worker)

สถานะ: ✅ เสร็จ 2026-12-27 และผ่านเกณฑ์ตรวจสอบบน Docker จริงด้วย worker 2 ตัวที่ไม่มี volume มี 6 จุดที่ต่างจากแผนด้านล่าง:
- ส่งไฟล์ต้นฉบับผ่าน S3 เฉพาะเมื่อใช้ `QUEUE_BACKEND=redis` คู่กับ S3 โหมดอื่น API กับ worker อยู่เครื่องเดียวกัน PDF จึงอยู่บนดิสก์เหมือนเดิม
- ครึ่งหนึ่งของคีย์ BYOK เดิมส่งผ่านดิสก์ร่วมเหมือนกัน (แผนไม่ได้เขียนไว้) ตอนนี้ไปกับไฟล์ต้นฉบับใน `inputs/{job_id}/`
- worker ลบ `inputs/{job_id}/` ทันทีที่งานจบ ไม่รอให้ผู้ใช้ลบตอน และอ่าน PDF เข้าหน่วยความจำโดยไม่เขียนลงดิสก์
- `.md` และ `.json` สร้างจากฐานข้อมูลทุกครั้ง เลิกเขียนไฟล์ เพื่อให้เครื่อง dev กับ Cloud ใช้โค้ดทางเดียวกัน
- ถ้าอัปโหลดเสียงขึ้น S3 ไม่ได้หลังลอง 3 ครั้ง งานจะขึ้นว่าล้มเหลว เพราะ API เปิดไฟล์ที่ค้างบนเครื่อง worker ไม่ได้
- ถ้าผู้ใช้ลบตอนระหว่างที่งานกำลังทำ worker จะไม่อัปโหลดเสียงที่ไม่มีใครลบได้อีก

ข้อจำกัด: ถ้าข้อมูลใน Redis หายก่อนงานเริ่ม PDF จะค้างใน `inputs/` จนกว่าผู้ใช้จะลบตอนนั้น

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

สถานะ: ✅ เสร็จ 2026-12-27 และผ่านเกณฑ์ตรวจสอบบน Docker จริงด้วย worker อย่างละ 2 ตัว มี 8 จุดที่ต่างจากแผนด้านล่างหรือแผนไม่ได้เขียนไว้:
- งานในคิว `podthai:audio` มีแค่เลขของตอน ส่วนสคริปต์ config เวลาแต่ละขั้น และข้อมูล OCR/LLM อ่านจากแถวของงานในฐานข้อมูล จึงไม่มีทางที่คีย์ BYOK จะติดไป และไม่ต้องเพิ่มคอลัมน์ (งานสังเคราะห์ใหม่ส่งสคริปต์ที่แก้แล้วกับ config ไปในคิว ซึ่งไม่มีคีย์เช่นกัน)
- `max_tries` อย่างเดียวไม่ทำให้เสียงถูกลองใหม่ เพราะ pipeline เก็บ exception ไว้เอง ขั้นเสียงจึงส่ง `Retry` ให้ ARQ (รวม 3 ครั้ง เว้น 10 แล้ว 20 วินาที) ระหว่างรอ หน้าเว็บขึ้นว่า "กำลังรอลองใหม่" และขึ้นว่าล้มเหลวเมื่อครั้งสุดท้ายพลาดเท่านั้น
- การเริ่มงานใหม่เพราะ worker หยุดก็นับรวมใน 3 ครั้งนี้ ถ้าเกิน งานจะขึ้นว่าล้มเหลว ไม่ค้างอยู่ตลอด (ปกติ ARQ ทิ้งงานที่ลองครบแล้วไปเงียบๆ)
- RTF และเวลารวมนับเฉพาะเวลาทำงานของสองขั้น ไม่นับเวลารอในคิวเสียงและครั้งที่ล้มเหลว
- `arq app.worker.WorkerSettings` ยังใช้ได้ตัวเดียวโดยอ่านทั้งสองคิว ARQ worker หนึ่งตัวอ่านได้คิวเดียว โปรเซสนี้จึงเปิด worker สองตัวไว้ข้างใน
- ชื่อฟังก์ชัน `arq_run_podcast` คงเดิม ไม่ได้เปลี่ยนเป็น `arq_run_text_stage`
- worker ทั้งสองใช้พอร์ต metrics 9100 เหมือนกัน เพราะอยู่คนละ container ใน Prometheus แยกเป็น job `podthai-text-worker` กับ `podthai-audio-worker`
- คีย์ LLM ของเซิร์ฟเวอร์ (`GEMINI_API_KEY`, `OPENAI_API_KEY`) ส่งให้ `text-worker` เท่านั้น

ข้อจำกัด: ถ้า worker ถูกปิดแบบกะทันหัน (SIGKILL หรือไฟดับ) งานจะเริ่มใหม่หลังผ่านไปราว 11 นาที เพราะ ARQ รอให้แน่ใจก่อนว่าไม่มีใครทำอยู่ และตอนอัปเดตจากเวอร์ชันก่อนแยก worker ให้รอคิวว่างก่อน เพราะไม่มีใครอ่านคิวเดิม (`arq:queue`) แล้ว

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
3. ความปลอดภัยของ BYOK key (หลังงานที่ 3 ให้ย้าย `delete_inputs` ไปท้ายขั้น text เพื่อลบคีย์และ PDF ก่อนส่งต่อ): ส่ง `llm_api_key` เข้าเฉพาะ `podthai:text` เท่านั้น เมื่อ `text-worker` สร้างสคริปต์เสร็จแล้วจะส่งต่อเข้า `podthai:audio` โดยไม่มี API key ติดไป และห้าม log หรือเก็บลง DB เด็ดขาด (ตาม Essential Invariant ข้อ 3)
4. ใน `docker-compose.yml` แยก service `worker` เป็น `text-worker` (`arq app.worker.TextWorkerSettings`) และ `audio-worker` (`arq app.worker.AudioWorkerSettings`) พร้อมพอร์ต metrics แยกกัน
5. คง `QUEUE_BACKEND=local` ให้รันต่อกัน 2 ขั้นในโปรเซสเดียวเหมือนเดิม เพื่อให้ local dev และ CI รันได้โดยไม่ต้องเปิด Redis

เกณฑ์ตรวจสอบ:
- สั่งสร้างงานผ่าน Redis ต้องเห็น `text-worker` ทำงานจบขั้น scripting แล้วส่งต่อให้ `audio-worker` ทำต่อจนเสร็จ
- สั่ง Resynthesize จากหน้า UI ต้องเข้า `podthai:audio` โดยตรงโดยไม่ผ่าน `text-worker`
- ทดสอบจำลอง TTS ล้มเหลวชั่วคราวแล้ว retry ต้องรันซ้ำเฉพาะขั้น audio โดยไม่เรียก LLM ซ้ำ

### งานที่ 5 (P1): Redis Pub/Sub สำหรับ SSE และ Prometheus Alert Rules

สถานะ: ✅ เสร็จ 2026-12-27 และผ่านเกณฑ์ตรวจสอบบน Docker จริง มี 6 จุดที่ต่างจากแผนด้านล่าง:
- ใช้ channel เดียว (`podthai:events`) แทน channel แยกตามงาน API แต่ละตัวจึงใช้ connection เดียวไม่ว่าจะมีคนเปิดดูกี่คน โค้ดอยู่ใน `backend/app/events.py`
- Pub/Sub ไม่รับประกันว่า event จะถึง ถ้าเงียบเกิน 5 วินาที stream จะเช็กฐานข้อมูลเอง (เดิมทุก 0.6 วินาที) การลบตอนระหว่างที่มีคนเปิดดูอยู่ก็ใช้ทางนี้ stream จึงปิดช้าลงเป็นไม่เกิน 5 วินาที
- ถ้าส่ง event ไม่ได้ใน 1 วินาที worker จะเขียน warning แล้วทำงานต่อ เพราะข้อมูลอยู่ในฐานข้อมูลแล้ว
- `WorkerMetricsDown` เปลี่ยนเป็น `TargetDown` ให้ครอบคลุม API ด้วย และเช็กกรณีที่ worker หายไปจาก DNS จนไม่มีค่า `up` เลย
- `HighJobFailureRate` ต้องมีงานล้มเหลวอย่างน้อย 2 งาน เพราะงานเดียวอาจเป็นแค่ PDF เสีย
- กฎมีเทสต์ใน `monitoring/prometheus/alerts_test.yml` และ CI รันด้วย `promtool`

ข้อจำกัด: ยังไม่มี Alertmanager จึงดู alert ได้ที่หน้า Prometheus เท่านั้น และถ้ารัน worker 2 ตัวแล้วหายไปตัวเดียว `TargetDown` อาจไม่ขึ้น เพราะ DNS ยังตอบตัวที่เหลือ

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
2. **แก้จุดค้างในไฟล์ Deploy (`infra/` และ `backend/fly.toml`):**
   - `infra/terraform/main.tf`:
     - แก้ไข `podthai_frontend` ให้รับ URL ของ `podthai_api` ผ่าน env var และให้ `frontend/Dockerfile` (Nginx) ใช้ `envsubst` แทนที่ `proxy_pass` แบบ dynamic แทนการ hardcode `http://api:8000`
     - ผูก Secret Manager สำหรับ `S3_ACCESS_KEY_ID` และ `S3_SECRET_ACCESS_KEY` (GCS HMAC keys) หรือเพิ่ม Cloud Run job/worker แยก
     - ตอนนี้ล็อก API ไว้ที่ 1 instance และเปิด CPU ตลอด เพราะคิวกับ SQLite อยู่ในเครื่องเดียวกัน หลังทำงานที่ 2 (PostgreSQL) และแยก worker แล้ว ค่อยเพิ่ม `max_instance_count` และลด `min_instance_count` เพื่อประหยัดค่าใช้จ่าย
   - `backend/fly.toml` สั่ง `fly deploy` จาก `backend/` (เส้นทางที่เร็วและถูกที่สุดสำหรับเดโมเดี่ยว):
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
- [x] ทำ **งานที่ 1**: เปิด Worker metrics `:9100` และเพิ่ม target ใน `prometheus.yml`
- [x] ทำ **งานที่ 2**: เพิ่ม `PostgresJobStore` (`asyncpg`) พร้อม factory สลับ SQLite/Postgres
- [x] เปิด Docker Desktop รัน `docker compose -f docker-compose.yml -f docker-compose.observability.yml up --build`
- [x] ทดสอบสร้างงาน 2 ถึง 3 ตอน ตรวจสอบว่าข้อมูลลง PostgreSQL, ไฟล์ลง MinIO และกราฟขึ้นจริงใน Grafana

### รอบที่ 2: แยก Text/Audio Workers, Stateless Storage และ Real-time SSE (2 ถึง 3 วัน)
- [x] ทำ **งานที่ 3**: เก็บ input PDF ลง S3/MinIO และให้ `/api/jobs/{id}/script` สร้างไฟล์จาก DB ได้
- [x] ทำ **งานที่ 4**: แยก `text-worker` กับ `audio-worker` และแยกคิว `podthai:text` / `podthai:audio`
- [x] ทำ **งานที่ 5**: เพิ่ม Redis Pub/Sub สำหรับ SSE และเพิ่ม `monitoring/prometheus/alerts.yml`
- [x] เพิ่ม unit/integration tests ครอบคลุมทุกส่วนที่แก้ และรัน `k6` ทดสอบโหลดบน Docker stack

### รอบที่ 3: Cloud Deploy, ป้องกัน Public Demo และสรุปหลักฐาน Portfolio (1 ถึง 2 วัน)
- [x] ทำ **งานที่ 6** ส่วนโค้ด: จำกัดงานต่อ IP และจำนวนหน้า PDF, `docker-compose.vps.yml` กับ Caddy และ[คู่มือ deploy](./deploy-azure.md) (เลือก Azure VM แล้ว จึงไม่แก้ Terraform ของ Cloud Run)
- [ ] Deploy ขึ้น Azure VM จริง (พักไว้ จะเปิดตอนใส่ผลงานในพอร์ตเพื่อไม่ให้เสียเงินก่อน ขั้นตอนพร้อมแล้วใน[คู่มือ](./deploy-azure.md))
- [x] ถ่ายภาพหลักฐาน Studio, Grafana, MinIO ปรับแผนภาพ Architecture และอัปเดต `README.md` + `docs/roadmap.md`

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

# Docker Compose validation (core + observability; ชุด observability ต้องตั้ง S3_* และ GRAFANA_PASSWORD ใน .env ก่อน)
cd ..
docker compose config -q
docker compose -f docker-compose.yml -f docker-compose.observability.yml config -q
```
