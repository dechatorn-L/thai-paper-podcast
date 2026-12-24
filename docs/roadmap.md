# Roadmap — PodThai Studio

แผนพัฒนา 4 เฟสสำหรับ **Thai Study / Paper-to-Podcast Generator** ตั้งแต่ MVP ใช้งานจริงไปจนถึงระบบ Production Cloud + DevOps เต็มรูปแบบ

คำศัพท์เฉพาะอ้างอิงจาก [GLOSSARY.md](../GLOSSARY.md) และการตัดสินใจด้านสถาปัตยกรรมอยู่ใน [docs/adr/](./adr/)

---

## เฟส 1: Core Pipeline, Web Studio & DevOps Foundation (เสร็จ 2026-12-24)

**เป้าหมาย:** สร้างระบบแปลง PDF/ข้อความภาษาไทย–อังกฤษเป็นไฟล์พอดแคสต์ `.mp3` ที่ใช้งานได้จริงทันทีแบบ Zero-Friction พร้อมมาตรฐาน DevOps พื้นฐานครบชุด

**ส่งมอบแล้ว:**
- **PDF & Thai NLP Engine:** PyMuPDF extraction (แก้ปัญหาสระ/วรรณยุกต์ไทยหายจาก `sort=True`), ลบ Header/Footer/เลขหน้าซ้ำ, ซ่อม Thai PDF PUA glyphs (`\uf700–\uf71a`), Protected-Span smart chunker และ Thai TTS normalizer ([ADR 0002](./adr/0001-architecture-and-thai-pdf-decisions.md))
- **Script Generator:** รองรับ Solo & 2-Host, 3 สไตล์ (`conversational`, `academic`, `exam_prep`), 3 ระดับความยาว, Gemini & OpenAI-compatible BYOK + Smart Local Extractive fallback ([ADR 0003](./adr/0001-architecture-and-thai-pdf-decisions.md))
- **TTS & FFmpeg Mastering:** Edge-TTS เสียงไทย 2 พิธีกร (`Premwadee`, `Niwat`) + FFmpeg `loudnorm -16 LUFS` + Studio Chimes + `ffprobe` exact timestamps ([ADR 0004](./adr/0001-architecture-and-thai-pdf-decisions.md))
- **Async API & Web Studio:** FastAPI + SQLite WAL + Dual-Mode Queue (`local` / `redis` ARQ) + SSE live stepper + Synced Transcript & Inline Resynthesize + Thai NLP Inspector + Prometheus `/metrics`
- **DevOps & CI:** Multi-stage Dockerfiles, `docker-compose.yml` (`redis`, `api`, `worker`, `frontend`), GitHub Actions CI, และไฟล์ตัวอย่าง `samples/demo-thai-ai-paper.pdf`

**หลักฐานการตรวจสอบ:**
- `ruff check` 0 errors, `pytest` **31/31 passed**, `tsc --noEmit` 0 errors, `vitest` **4/4 passed**, `vite build` ผ่าน, `docker compose config -q` ผ่าน
- Live E2E บน `samples/demo-thai-ai-paper.pdf` ผ่าน Vite Proxy → FastAPI → Edge-TTS → FFmpeg: ได้ `.mp3` ยาว **111.16 วินาที (2.67 MB)**, **RTF = 0.623x**, SSE 13 events

---

## เฟส 2: Visual Verification, OCR Fallback & Local Open-Source TTS

**เป้าหมาย:** ปิดช่องว่างการใช้งานกับไฟล์ PDF สแกนที่เป็นภาพ และเพิ่มตัวเลือก TTS แบบรันออฟไลน์บนเครื่อง/GPU เองโดยไม่พึ่ง Edge-TTS อย่างเดียว

**ขอบเขตงาน:**
- ทดสอบเปิดใช้งานจริงบนเบราว์เซอร์ Chrome + มือถือ และรันทดสอบ `docker compose up --build` แบบเต็มสแต็กบน Docker Desktop
- เพิ่ม **Scanned PDF OCR Fallback** (เช่น Typhoon OCR / PaddleOCR / Vision LLM BYOK) เมื่อ `pymupdf` ตรวจพบหน้า PDF ที่ไม่มีชั้นข้อความ
- เพิ่ม Pluggable TTS Adapters ใน `tts_engine.py`:
  - **Local Piper / Kokoro / F5-TTS (Thai)** สำหรับรันออฟไลน์หรือรันบน GPU Worker พร้อมเปรียบเทียบ Latency และ RTF
- เพิ่มตัวเลือก Custom Pronunciation Dictionary (พจนานุกรมคำอ่านเฉพาะทางที่ผู้ใช้กำหนดเอง เช่น ชื่ออาจารย์ ชื่อโมเดล หรือตัวย่อเฉพาะคณะ)

**คำถามที่ยังเปิดอยู่:**
- สำหรับโหมด Local GPU TTS จะเลือกโมเดลเปิดตัวใดเป็น default (Piper เร็วมากบน CPU vs F5-TTS ไทยคุณภาพสูงบน GPU)?

---

## เฟส 3: Cloud Deployment, Observability Stack & Load Testing (วิชา DevOps & Cloud)

**เป้าหมาย:** ยกระดับสู่ Production Cloud Architecture สำหรับนำเสนอในวิชา `Practical DevOps and Cloud Engineering` และเป็นผลงานหลักใน Portfolio

**ขอบเขตงาน:**
- แยก Storage ออกจาก Local Disk เป็น **PostgreSQL** (metadata) + **Object Storage** (MinIO สำหรับ local / Cloudflare R2 หรือ GCS สำหรับ cloud) พร้อม Signed URLs
- เพิ่ม **Prometheus + Grafana** ใน `docker-compose.observability.yml` พร้อม Dashboard แสดง P95 Latency ราย stage, Queue Depth, RTF distribution และ LLM Fallback Rate
- เขียนสคริปต์ **Load Testing** ด้วย `k6` หรือ `Locust` ทดสอบ concurrent requests และสรุปกราฟ throughput + ต้นทุนต่อ 1,000 นาทีเสียงลงใน `README.md`
- Deploy ขึ้น Cloud จริง (เช่น Cloud Run / Fly.io / VPS + Caddy HTTPS) พร้อม Infrastructure-as-Code (`Terraform` หรือสคริปต์ Provisioning) และ Automated CD ใน GitHub Actions

---

## เฟส 4: Multi-Paper Study Companion & Podcast Distribution

**เป้าหมาย:** ต่อยอดจาก "เอกสารเดียวต่อตอน" เป็นเครื่องมือช่วยเรียนและทบทวนประจำวัน

**ขอบเขตงาน:**
- **Multi-PDF Synthesis:** อัปโหลดหลายสไลด์หรือเปเปอร์หลายฉบับมาสรุปเปรียบเทียบกันในพอดแคสต์ตอนเดียว
- **Active Recall Mode:** สร้างคำถามทบทวน 3–5 ข้อท้ายตอนพร้อมเว้นช่วงให้คิดและเฉลยด้วยเสียง
- **Private RSS Feed Export:** สร้างลิงก์ RSS ส่วนตัวเพื่อให้เปิดฟังตอนที่สร้างไว้บนแอปพอดแคสต์ในมือถือ (Apple Podcasts / Pocket Casts / Spotify) ได้โดยตรง
