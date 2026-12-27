from __future__ import annotations

from app.models import SampleDocument, VoiceOption

# The Studio uses the first two as the default voices of host A and host B
VOICE_OPTIONS: list[VoiceOption] = [
    VoiceOption(
        id="en-US-AvaMultilingualNeural",
        label="เอวา (หญิง · Multilingual ไทย-อังกฤษ)",
        gender="female",
        locale="multilingual",
        description="เสียงหญิง Multilingual อ่านไทยปนศัพท์อังกฤษแม่นยำ (ค่าเริ่มต้นของพิธีกร A)",
    ),
    VoiceOption(
        id="th-TH-NiwatNeural",
        label="นิวัฒน์ (ชาย · ไทยธรรมชาติ)",
        gender="male",
        locale="th-TH",
        description="โทนเสียงทุ้ม ฟังสบาย เหมาะเป็น Co-host ถาม-ตอบ หรือผู้บรรยายเดี่ยว",
    ),
    VoiceOption(
        id="th-TH-PremwadeeNeural",
        label="เปรมวดี (หญิง · ไทยธรรมชาติ)",
        gender="female",
        locale="th-TH",
        description="โทนเสียงชัดเจน สุภาพ เหมาะเป็น Host หลักเล่าสรุปเปเปอร์และเนื้อหาวิชาการ",
    ),
    VoiceOption(
        id="en-US-AndrewMultilingualNeural",
        label="แอนดรูว์ (ชาย · Multilingual ไทย-อังกฤษ)",
        gender="male",
        locale="multilingual",
        description="เสียงชาย Multilingual โทนพอดแคสต์ พูดไทยและศัพท์เทคนิคอังกฤษได้ลื่นไหล",
    ),
]

SAMPLE_DOCUMENTS: list[SampleDocument] = [
    SampleDocument(
        id="paper-tts-distillation",
        title="สรุปเปเปอร์: Knowledge Distillation สำหรับโมเดลสังเคราะห์เสียงภาษาไทยความหน่วงต่ำ",
        category="AI Research Paper",
        description="ตัวอย่างบทความวิจัยภาษาไทยปนอังกฤษ มีตัวเลข เปอร์เซ็นต์ สูตร วงเล็บ และศัพท์เทคนิค",
        text=(
            "บทคัดย่อ: งานวิจัยนี้นำเสนอแนวทาง Knowledge Distillation สำหรับโมเดล Text-to-Speech (TTS) "
            "ภาษาไทยแบบ Zero-shot Voice Cloning เพื่อลดขนาดพารามิเตอร์และเร่งความเร็วการสังเคราะห์เสียง "
            "(Inference Speedup) บนอุปกรณ์ที่มีทรัพยากรจำกัด [1, 2]\n\n"
            "1. ปัญหาและแรงจูงใจ (Motivation): โมเดล TTS ยุคใหม่ เช่น Flow Matching และ Autoregressive Codec "
            "ให้คุณภาพเสียงใกล้เคียงมนุษย์ แต่มีค่าความหน่วงสูง (Latency >= 850ms) และใช้หน่วยความจำ GPU มาก "
            "ทำให้ต้นทุนการให้บริการบนระบบ Cloud สูงถึง $0.015 ต่อ 1,000 ตัวอักษร หรือประมาณ ฿520 ต่อแสนประโยค\n\n"
            "2. วิธีการทดลอง (Methodology): เราออกแบบสถาปัตยกรรม Teacher-Student โดยใช้โมเดล Teacher "
            "ขนาด 320M พารามิเตอร์ ถ่ายทอดความรู้ผ่าน Acoustic Feature Alignment และ Mel-Spectrogram Loss "
            "ไปยังโมเดล Student ขนาด 45M พารามิเตอร์ ร่วมกับการรันแบบ FP16 Mixed Precision และระบบเตรียมข้อความ "
            "ภาษาไทย (Thai Text Normalization) ที่ป้องกันการตัดผ่าตัวเลข เช่น 98.5%, อัตราส่วน 16:9 และความซับซ้อน O(n log n)\n\n"
            "3. ผลการทดลอง (Experimental Results): จากการทดสอบกับชุดข้อมูลภาษาไทย 1,250 ประโยค พบว่า "
            "โมเดล Student v2.1 เร็วขึ้น 5.3x เมื่อเทียบกับ Teacher ลดการใช้ VRAM ลง 40%–70% "
            "โดยยังคงค่า Speaker Similarity (SIM >= 0.89) และอัตราความผิดพลาดระดับตัวอักษร CER = 2.4% ± 0.3% "
            "นอกจากนี้ค่า Real-Time Factor (RTF) ลดลงเหลือ 0.14 ทำให้สามารถรองรับผู้ใช้พร้อมกันได้มากกว่าเดิมอย่างชัดเจน\n\n"
            "4. สรุปและแนวทางต่อยอด: การผสาน Knowledge Distillation เข้ากับ Thai Text Preprocessing "
            "ช่วยลดช่องว่างระหว่างงานวิจัยกับการใช้งานจริง (Production Deployment) โดยในอนาคตสามารถต่อยอดด้วย "
            "INT8 Quantization และระบบคิวงานแบบ Asynchronous (Redis + Worker) เพื่อรองรับการขยายระบบอัตโนมัติ"
        ),
    ),
    SampleDocument(
        id="lecture-devops-containers",
        title="สรุปเลกเชอร์: Docker, Async Queue และ Observability สำหรับระบบ AI Production",
        category="DevOps & Cloud Lecture",
        description="ชีทสรุปวิชา Practical DevOps and Cloud Engineering เน้น Docker Multi-stage, Redis Queue และ Prometheus",
        text=(
            "บทที่ 4: การนำระบบ AI ขึ้น Production ด้วย Container และ Asynchronous Architecture\n\n"
            "ทำไมระบบ AI ไม่ควรประมวลผลหนักๆ ใน HTTP Request ตรงๆ? "
            "งานด้าน AI เช่น การอ่าน PDF, เรียก LLM หรือสังเคราะห์เสียง TTS มักใช้เวลา 10–60 วินาที "
            "หากให้ FastAPI รอจนเสร็จในคำขอเดียวจะเกิด Timeout (HTTP 504) และบล็อก Worker จนผู้ใช้คนอื่นเข้าไม่ได้\n\n"
            "สถาปัตยกรรมที่แนะนำคือ Producer-Consumer Pattern -> API รับงานแล้วสร้าง Job ID ทันทีภายใน < 50ms "
            "จากนั้นส่งงานเข้า Redis Queue (เช่น ARQ หรือ Celery) ให้ Background Worker ดึงไปประมวลผลทีละขั้น "
            "และส่งสถานะความคืบหน้ากลับไปที่หน้าเว็บผ่าน Server-Sent Events (SSE)\n\n"
            "แนวปฏิบัติสำคัญด้าน DevOps มี 3 ประการ ได้แก่:\n"
            "- Multi-stage Dockerfile: แยกขั้นตอน Build ออกจาก Runtime เพื่อลดขนาด Image จาก 1.8GB เหลือราว 350MB\n"
            "- Health Check & Graceful Degradation: แยก /health (Liveness) กับ /ready (Readiness) "
            "และมีโหมดสำรองเมื่อบริการภายนอกล่ม เช่น สลับจาก Cloud LLM มาใช้ Local Fallback อัตโนมัติ\n"
            "- AI Observability: ไม่ดูแค่ HTTP 200 แต่ต้องวัด P95 Latency, Queue Depth, Fallback Rate "
            "และ Real-Time Factor (RTF) ผ่าน Prometheus /metrics เพื่อให้จับคอขวดได้ก่อนระบบล่มจริง"
        ),
    ),
]
