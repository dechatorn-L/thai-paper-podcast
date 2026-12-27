# ADR 0001–0004: Core Architecture & Thai PDF/Audio Engineering Decisions

**Date:** 2026-12-24  
**Status:** Accepted & Implemented (Phase 1 MVP)

เอกสารนี้บันทึกการตัดสินใจเชิงสถาปัตยกรรมที่สำคัญใน Phase 1 พร้อมเหตุผลและผลลัพธ์จากการทดสอบจริง

---

## ADR 0001: Dual-Mode Async Queue (`local` asyncio vs `redis` ARQ) + SSE Progress

- **Context:** การแปลง PDF และสังเคราะห์เสียง TTS หลายชิ้นส่วนใช้เวลา 20–90 วินาที ไม่สามารถรันแบบ synchronous ใน HTTP request ได้ แต่หากบังคับให้ผู้พัฒนาต้องติดตั้งและเปิด Redis ตลอดเวลาจะทำให้รันทดสอบบนเครื่องลำบาก
- **Decision:** ออกแบบ `JobQueueManager` (`backend/app/queue.py`) ให้รองรับ 2 โหมดผ่านตัวแปรสภาพแวดล้อม `QUEUE_BACKEND`:
  - `local` (default สำหรับ dev): ใช้ in-process `asyncio.Queue` worker pool เริ่มต้นใน FastAPI lifespan
  - `redis` (default ใน `docker-compose.yml`): ส่งงานผ่าน `arq` เข้า Redis ให้ container `text-worker` เขียนสคริปต์ แล้วส่งต่อให้ `audio-worker` ทำเสียง (หรือ `arq app.worker.WorkerSettings` ทำทั้งสองคิวในโปรเซสเดียว)
  - อัปเดตความคืบหน้าผ่าน Server-Sent Events (`/api/jobs/{id}/events`) โดยใช้ in-memory subscriber ในโหมด `redis` worker ส่ง event ผ่าน Redis Pub/Sub (`podthai:events`) แล้ว API แจกต่อให้ subscriber ชุดเดียวกัน ถ้าเงียบเกิน 5 วินาที stream จะเช็กฐานข้อมูลเอง เพราะ Pub/Sub ไม่รับประกันว่า event จะถึง
- **Consequences:** รันบนเครื่องด้วยคำสั่งเดียวโดยไม่ต้องลง Redis และสเกลออกเป็น API + Multiple Workers ใน Docker/Cloud ได้โดยไม่แก้โค้ด business logic

---

## ADR 0002: PyMuPDF Extraction Without `sort=True` + Thai PDF PUA Repair

- **Context:** ระหว่างการทดสอบกับไฟล์ PDF ภาษาไทยจริง (`CPSU-COOP08D1.pdf` และ `demo-thai-ai-paper.pdf`) พบปัญหาใหญ่ 2 ข้อ:
  1. `page.get_text("text", sort=True)` ใน PyMuPDF ทำให้สระบน/ล่างและวรรณยุกต์ภาษาไทยหายเกือบทั้งหมด (เช่น `สรุปเปเปอร์` กลายเป็น `สรปเปเปอร`) เพราะการจัดเรียงตาม bounding box ของ PyMuPDF ทิ้ง zero-width/overlapping combining glyphs
  2. ฟอนต์ไทยยอดนิยมบน Windows/Word/LaTeX มักฝังอักขระสระและวรรณยุกต์บางตัวเป็น Private Use Area (`\uf700–\uf71a`), สระอำแยกนิคหิต (`\u0e4d\u0e32`), หรือ soft hyphen (`\u00ad`)
- **Decision:**
  - ใช้ `page.get_text("text")` (ห้ามเปิด `sort=True`) ใน `pdf_extractor.py`
  - เพิ่มตารางซ่อม Thai PDF PUA (`_THAI_PDF_PUA_MAP`), ซ่อมวรรณยุกต์เลื่อนตำแหน่ง, รวมสระอำแยกนิคหิตพร้อมวรรณยุกต์ (`_TONE_DECOMPOSED_SARA_AM_RE`) และจัดการ soft hyphen ใน `thai_text_engine.py`
  - ล็อคด้วย automated regression test ใน `tests/test_thai_text_engine.py`
- **Consequences:** ดึงข้อความจาก PDF ภาษาไทยได้ครบสระและวรรณยุกต์ พร้อมส่งต่อให้ Chunker และ TTS อ่านถูกต้อง

---

## ADR 0003: Ephemeral BYOK LLM Scripting with Automatic Local Extractive Fallback

- **Context:** ต้องการให้สคริปต์พอดแคสต์มีคุณภาพสูงเมื่อใช้ Cloud LLM (Gemini / OpenAI-compatible) แต่ต้องไม่บังคับจ่ายเงินหรือเก็บ API Key ของผู้ใช้ไว้บนเซิร์ฟเวอร์ และต้องไม่พังหาก API Key หมดอายุหรือเน็ตขัดข้อง
- **Decision:**
  - กำหนด `GenerationConfig.llm_api_key` ด้วย `exclude=True` เพื่อป้องกันการ serialize ลง SQLite หรือ API response โดยเด็ดขาด
  - ในโหมด Redis แยกคีย์เป็นสองส่วน (one-time pad) ส่วนหนึ่งอยู่ใน Redis อีกส่วนอยู่กับไฟล์ต้นฉบับของงาน (โฟลเดอร์ของงาน หรือ `inputs/` ใน S3 เมื่อ worker ไม่แชร์ดิสก์กับ API) และถูกลบเมื่อเขียนสคริปต์เสร็จ โดยคิวงานเสียงไม่มีคีย์ ข้อมูลที่ Redis เขียนลงดิสก์จึงย้อนกลับเป็นคีย์ไม่ได้
  - สร้าง `generate_local_extractive_script()` ด้วย TF-IDF-style sentence ranking + metric/position weighting + โครงสร้างบทพูดภาษาไทยทั้ง Solo และ 2-Host ทำหน้าที่ทั้งโหมด default ฟรี และโหมด **Graceful Degradation** เมื่อ Cloud LLM ล้มเหลว (พร้อมบันทึก metric `podcast_llm_fallbacks_total`)
- **Consequences:** ใช้งานและทดสอบได้ทันทีแบบ Zero-Key และยังคงทำงานต่อได้อย่างมั่นคงเมื่อเชื่อมต่อ Cloud LLM

---

## ADR 0004: Pure-Python Studio Chimes + Two-Stage FFmpeg Mastering (`-16 LUFS`)

- **Context:** การต่อไฟล์ MP3 จาก TTS ตรงๆ ด้วย stream copy มักเกิดเสียงคลิก/กระตุกระหว่างช่วงและระดับความดังไม่เท่ากันระหว่างเสียงพิธีกร ส่วนการใช้สูตร `aevalsrc` ของ FFmpeg มีความเสี่ยงเรื่องการ escape เครื่องหมายจุลภาคข้ามแพลตฟอร์ม Windows/Linux
- **Decision:**
  - สังเคราะห์ Studio Intro/Outro Chime ด้วย Python มาตรฐาน (`wave` + `math`, 24kHz mono PCM) เพื่อให้ทำงานเหมือนกัน 100% ทุก OS และไม่มี overhead ของ subprocess
  - แปลงทุก TTS chunk เป็น 24kHz mono PCM WAV ก่อนรวมด้วย FFmpeg concat demuxer พร้อมช่วงเงียบคั่นจังหวะ (`160ms` ภายใน turn, `280ms` พิธีกรคนเดิม, `420ms` สลับพิธีกร)
  - วัดความยาวแต่ละ turn จาก WAV ด้วย `ffprobe` เพื่อคำนวณ `start_sec` / `end_sec` ที่แม่นยำสำหรับ Synced Transcript
  - Master ขั้นสุดท้ายด้วย `loudnorm=I=-16:TP=-1.5:LRA=11` เป็น MP3 44.1kHz stereo 192kbps
- **Consequences:** ไฟล์เสียงเรียบเนียนระดับพอดแคสต์ ไม่มีรอยต่อกระตุก และ Timestamp ซิงก์กับข้อความได้ตรงจังหวะ
