"""Limits for a server that is open to the internet: jobs per visitor, PDF pages, and who may read /metrics."""

from __future__ import annotations

import os
import uuid

import httpx
import pymupdf
import pytest
from arq.connections import RedisSettings, create_pool
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app import queue
from app.config import Settings
from app.main import create_app
from app.queue import JobQueueManager

TEXT_JOB = {
    "text": "การเรียนรู้ของเครื่องช่วยวิเคราะห์ข้อมูลได้อย่างรวดเร็วและแม่นยำมากขึ้น",
    "config": {"mode": "solo", "duration": "quick"},
}
TRUSTED_PROXIES = "10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"  # as in docker-compose.vps.yml


def _pdf(pages: int) -> bytes:
    with pymupdf.open() as doc:
        for _ in range(pages):
            doc.new_page().insert_text((40, 40), "A short page of text about machine learning.")
        return doc.tobytes()


def _send_pdfs(client: TestClient, *files: bytes) -> httpx.Response:
    if len(files) == 1:
        return client.post("/api/jobs/pdf", files={"file": ("a.pdf", files[0])})
    return client.post("/api/jobs/multi-pdf", files=[("files", (f"{i}.pdf", f)) for i, f in enumerate(files)])


def test_every_way_to_start_a_job_uses_the_same_quota(tmp_path) -> None:
    settings = Settings(data_dir=tmp_path, tts_engine="mock", max_jobs_per_hour_per_ip=4)
    with TestClient(create_app(settings=settings)) as client:
        # Refused requests cost nothing.
        assert client.post("/api/jobs/text", json={"text": ""}).status_code == 422
        assert client.post("/api/jobs/pdf", files={"file": ("a.txt", b"x")}).status_code == 400

        job = client.post("/api/jobs/text", json=TEXT_JOB)
        assert job.status_code == 202
        text = "สวัสดีครับ"
        turn = {"speaker_id": "host_a", "speaker_name": "A", "voice": "v", "raw_text": text, "tts_text": text}
        edited = {"turns": [{"index": 0, **turn}]}
        edit_url = f"/api/jobs/{job.json()['id']}/resynthesize"
        assert client.post(edit_url, json=edited).status_code == 202
        assert _send_pdfs(client, _pdf(1)).status_code == 202
        assert _send_pdfs(client, _pdf(1), _pdf(1)).status_code == 202

        for refused in (
            client.post("/api/jobs/text", json=TEXT_JOB),
            client.post(edit_url, json=edited),
            _send_pdfs(client, _pdf(1)),
            _send_pdfs(client, _pdf(1), _pdf(1)),
        ):
            assert refused.status_code == 429
            assert "4 ตอนต่อชั่วโมง" in refused.json()["detail"]
            assert 3500 < int(refused.headers["retry-after"]) <= 3600
        assert len(client.get("/api/jobs").json()) == 4
        assert client.get("/api/voices").status_code == 200


def test_quota_follows_the_visitor_and_not_what_the_visitor_claims(tmp_path) -> None:
    settings = Settings(data_dir=tmp_path, tts_engine="mock", max_jobs_per_hour_per_ip=1)
    app = ProxyHeadersMiddleware(create_app(settings=settings), trusted_hosts=TRUSTED_PROXIES)
    with TestClient(app, client=("172.18.0.5", 5000)) as client:

        def send(forwarded_for: str) -> int:
            headers = {"X-Forwarded-For": forwarded_for}
            return client.post("/api/jobs/text", json=TEXT_JOB, headers=headers).status_code

        assert send("203.0.113.7, 172.18.0.9") == 202
        assert send("203.0.113.8, 172.18.0.9") == 202  # somebody else
        assert send("203.0.113.7, 172.18.0.9") == 429
        assert send("198.51.100.1, 203.0.113.7, 172.18.0.9") == 429  # the first address is made up


async def test_quota_starts_again_after_an_hour(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    monkeypatch.setattr(queue.time, "monotonic", lambda: now)
    manager = JobQueueManager(Settings(data_dir=tmp_path), store=None)
    assert await manager.count_submission("a") == (1, 3600)
    now += 3599
    assert await manager.count_submission("a") == (2, 1)
    now += 1
    assert await manager.count_submission("a") == (1, 3600)
    assert await manager.count_submission("b") == (1, 3600)


@pytest.mark.skipif(not os.environ.get("TEST_REDIS_URL"), reason="needs TEST_REDIS_URL")
async def test_quota_in_redis_is_shared_and_expires(tmp_path) -> None:
    client = f"test-{uuid.uuid4().hex}"
    pool = await create_pool(RedisSettings.from_dsn(os.environ["TEST_REDIS_URL"]))
    managers = [JobQueueManager(Settings(data_dir=tmp_path), store=None) for _ in range(2)]
    for manager in managers:
        manager._arq_pool = pool
    try:
        assert await managers[0].count_submission(client) == (1, 3600)
        await pool.expire(f"podthai:jobs-from:{client}", 50)
        # A later job must not push the end of the hour back.
        assert await managers[1].count_submission(client) == (2, 50)
    finally:
        await pool.delete(f"podthai:jobs-from:{client}")
        await pool.aclose()


def test_pdf_page_limit(tmp_path) -> None:
    settings = Settings(data_dir=tmp_path, tts_engine="mock", max_pdf_pages=2)
    with TestClient(create_app(settings=settings)) as client:
        assert _send_pdfs(client, _pdf(2)).status_code == 202
        for refused in (_send_pdfs(client, _pdf(3)), _send_pdfs(client, _pdf(1), _pdf(3))):
            assert refused.status_code == 413
            assert "3 หน้า" in refused.json()["detail"]
        assert _send_pdfs(client, b"%PDF-1.4 damaged").status_code == 400
        assert len(client.get("/api/jobs").json()) == 1


def test_metrics_need_the_password_from_outside(tmp_path) -> None:
    settings = Settings(data_dir=tmp_path, tts_engine="mock", app_password="pw")
    outside = {"X-Forwarded-For": "203.0.113.7"}
    with TestClient(create_app(settings=settings)) as client:
        assert client.get("/metrics").status_code == 200  # Prometheus, inside the Docker network
        assert client.get("/metrics", headers=outside).status_code == 401
        assert client.get("/metrics", headers=outside, auth=("me", "pw")).status_code == 200
        assert client.get("/health", headers=outside).status_code == 200
