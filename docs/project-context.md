# Project Context & Goals — PodThai Studio

เอกสารนี้สรุปบริบท เป้าหมายการเรียนรู้ และมาตรฐานพอร์ตโฟลิโอที่เกี่ยวข้องกับโปรเจกต์ `thai-paper-podcast` (คัดเฉพาะส่วนที่เกี่ยวข้องและปลอดภัยตาม NDA จากคลัง `knowledge-profile`) เพื่อให้ทั้งเจ้าของโปรเจกต์และ AI Agent ที่เปิดทำงานในโฟลเดอร์นี้โดยตรงเข้าใจเป้าหมายระยะยาวตรงกัน

---

## 1. เจ้าของโปรเจกต์และตำแหน่งงานเป้าหมาย

- **เจ้าของโปรเจกต์:** นักศึกษาชั้นปีที่ 4 ภาคการศึกษาที่ 2 สาขาวิชาวิทยาการคอมพิวเตอร์ มหาวิทยาลัยศิลปากร
- **พื้นฐานที่นำมาต่อยอดในโปรเจกต์นี้:**
  - ประสบการณ์งานวิจัยด้าน Speech/TTS, Audio Processing, Document AI และ Thai Text Preprocessing/Regression Testing
  - ประสบการณ์พัฒนา Full-Stack Web (React 19, TypeScript, Tailwind CSS v4, Vite, Python REST API, Vitest, Pytest) และ Spec-driven Workflow (`AGENTS.md`, `PRODUCT.md`, `DESIGN.md`, `GLOSSARY.md`, ADR)
- **สายงานเป้าหมายใน Portfolio / Resume:**
  1. **AI Engineer / Applied AI Engineer** (Primary)
  2. **Speech & Audio ML Engineer**
  3. **Full-Stack AI Developer / MLOps Engineer**

---

## 2. เป้าหมายทางวิชาการและช่องว่างทักษะที่โปรเจกต์นี้ใช้ปิด

โปรเจกต์นี้ถูกเลือกจากแผนโปรเจกต์ส่วนตัว (`ไอเดียที่ 1: Thai Study / Paper-to-Podcast Generator` ผสานแนวคิด `Thai Lecture-to-Podcast Cloud Platform`) เพื่อตอบโจทย์ 3 เรื่องพร้อมกัน:

1. **ใช้งานจริงในชีวิตประจำวัน:** แปลงเปเปอร์วิจัยและชีทเรียน PDF ภาษาไทย/อังกฤษเป็นไฟล์เสียงพอดแคสต์ฟังระหว่างเดินทางหรือออกกำลังกาย
2. **เชื่อมโยงวิชา `520347-165 Practical DevOps and Cloud Engineering` (เทอม 4/2):** ใช้เป็นโปรเจกต์จริงสำหรับลงมือทำ Containerization, Async Worker Architecture, CI/CD, Observability และ Cloud Deployment
3. **ปิดช่องว่างสำคัญ 2 ข้อก่อนเรียนจบ:**
   - ยกระดับจาก `http.server` / `localStorage` สู่ **Production Backend + Queue + Persistence** (`FastAPI` + `Redis/ARQ` + `SQLite` → `PostgreSQL` & Object Storage)
   - มีผลงาน **Docker + CI/CD + Prometheus/Grafana + Cloud URL + Load Test Report** ที่วัดผลเชิงปริมาณได้จริง

---

## 3. DevOps & AI Production Checklist (เกณฑ์ 6 ข้อสำหรับยกระดับพอร์ตโฟลิโอ)

| ข้อ | เกณฑ์มาตรฐาน Production | สถานะปัจจุบันในโปรเจกต์ | งานต่อยอด / Runtime Deployment |
| :-: | :--- | :---: | :--- |
| 1 | **Containerization:** Multi-stage `Dockerfile` + `docker-compose.yml` รันทั้งระบบด้วยคำสั่งเดียว | ✅ ทำครบแล้ว | รัน `docker compose up --build` เมื่อเปิด Docker Desktop |
| 2 | **CI/CD สำหรับ AI:** GitHub Actions รัน Lint + Unit/Regression Tests + Audio/RTF Gate + CD GHCR | ✅ ทำครบแล้ว | Push tag `v*` เพื่อ trigger CD workflow |
| 3 | **AI Observability & Metrics:** เก็บ P95 Latency ราย stage, **RTF**, OCR, Fallback Rate + Prometheus/Grafana | ✅ ทำครบแล้ว | เปิด Grafana `:3000` ผ่าน `docker-compose.observability.yml` |
| 4 | **Async Architecture & Reliability:** `FastAPI` + `Redis/ARQ` + SSE + `/health` `/ready` + LLM/TTS Fallbacks | ✅ ทำครบแล้ว | ใช้ Edge-TTS และสลับเสียงสำรองอัตโนมัติเมื่อเสียงหลักล่ม |
| 5 | **Cloud Deployment & IaC:** S3/MinIO/R2 SigV4 Storage + PostgreSQL + Terraform Cloud Run + Fly.io + Caddy | ✅ ทำครบแล้ว (IaC พร้อม) | เลือก Azure VM แล้ว จะเปิดตอนใส่ผลงานในพอร์ต ตาม[คู่มือ](./deploy-azure.md) |
| 6 | **Load Testing & Cost Report:** สคริปต์ `k6` + `Locust` + Python Benchmark พร้อมผลวัดจริงและต้นทุนใน `README.md` | ✅ ทำครบแล้ว | `k6` บน stack เต็ม: 25 ผู้ใช้พร้อมกัน ล้มเหลว 0, P95 10.57 ms, avg RTF 0.179x (เสียง mock) |

---

## 4. หลักการทำงานและรูปแบบทางวิศวกรรมที่ยึดถือในโปรเจกต์นี้

- **Clean-Room Open-Source & NDA Safety:** โค้ด Thai NLP (`thai_text_engine.py`), ชุดทดสอบ และเอกสารตัวอย่างทั้งหมดต้องเขียนใหม่แบบ Open-source 100% ห้ามนำโค้ดภายใน โมเดลปิด ชุดข้อมูลลูกค้า หรือชื่อองค์กรภายนอกที่ติด NDA เข้ามาในรีโพนี้โดยเด็ดขาด
- **Regression-First Thai NLP:** ทุกบั๊กที่เจอจากไฟล์ PDF หรือข้อความภาษาไทยจริง (เช่น PyMuPDF `sort=True` ทำสระหาย, Thai PDF PUA glyphs, สระอำแยกนิคหิต, วงเล็บซ้อน, ตัวเลข/สูตร) ต้องเพิ่มเป็นเคสทดสอบถาวรใน `backend/tests/test_thai_text_engine.py`
- **Fault Tolerance & Zero-Friction Fallback:** ระบบต้องรันเดโมและทดสอบได้เสมอแม้ไม่มี API Key หรือไม่มี Redis (`local` queue, `local_extractive` script fallback, `mock` TTS engine สำหรับ CI)
- **Lightweight Ephemeral BYOK:** เชื่อม Cloud LLM (Gemini / OpenAI-compatible) ผ่าน Native Async HTTP (`httpx`) โดยไม่เก็บ API Key ลงฐานข้อมูลและไม่พึ่ง SDK ขนาดใหญ่โดยไม่จำเป็น

---

## 5. คำค้นสำคัญสำหรับ Resume & การนำเสนอ

`Python`, `FastAPI`, `Asyncio`, `Redis`, `ARQ`, `Server-Sent Events (SSE)`, `Thai NLP`, `PyMuPDF`, `Edge-TTS`, `FFmpeg (-16 LUFS)`, `Real-Time Factor (RTF)`, `Prometheus`, `Docker Multi-stage`, `Docker Compose`, `Nginx`, `GitHub Actions CI`, `React 19`, `TypeScript`, `Tailwind CSS v4`, `Pytest`, `Vitest`
