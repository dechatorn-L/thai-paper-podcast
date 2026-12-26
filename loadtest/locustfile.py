"""Locust load test for PodThai Studio API (preprocess preview, job ingest, RSS, and health)."""

from __future__ import annotations

from locust import HttpUser, between, task

SAMPLE_TEXT = (
    "บทคัดย่อ: งานวิจัยนี้นำเสนอแนวทาง Knowledge Distillation สำหรับโมเดล TTS ภาษาไทย v2.1 "
    "เร็วขึ้น 5.3x ลด VRAM ลง 40%–70% ใช้เวลา 120ms บนการ์ด 16GB โดยรักษาค่า SIM >= 0.89 "
    "และความซับซ้อน O(n log n) ต้นทุนลดจาก ฿1,500 เหลือ $12.50 ต่อเดือน"
)


class PodThaiStudioUser(HttpUser):
    wait_time = between(0.2, 0.8)

    @task(5)
    def preview_thai_nlp(self) -> None:
        self.client.post(
            "/api/preprocess/preview",
            json={"text": SAMPLE_TEXT, "max_chunk_chars": 140, "strip_citations": True},
        )

    @task(2)
    def check_health_and_rss(self) -> None:
        self.client.get("/health")
        self.client.get("/api/rss.xml")

    @task(1)
    def submit_async_job(self) -> None:
        self.client.post(
            "/api/jobs/text",
            json={
                "text": SAMPLE_TEXT,
                "source_name": "locust-bench.txt",
                "config": {
                    "mode": "solo",
                    "length": "quick",
                    "add_intro_outro": False,
                    "tts_engine": "mock",
                },
            },
        )
