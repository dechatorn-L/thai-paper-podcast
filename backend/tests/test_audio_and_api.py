"""Integration tests for FastAPI endpoints, async job queue, FFmpeg audio stitching, and SSE."""

from __future__ import annotations

import json
import time

import pymupdf
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.samples import SAMPLE_DOCUMENTS


def _make_test_client(tmp_path) -> TestClient:
    settings = Settings(
        data_dir=tmp_path / "data",
        queue_backend="local",
        tts_engine="mock",
        tts_concurrency=2,
    )
    app = create_app(settings=settings)
    return TestClient(app)


def _wait_for_job_completion(client: TestClient, job_id: str, timeout_sec: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        resp = client.get(f"/api/jobs/{job_id}")
        assert resp.status_code == 200
        data = resp.json()
        if data["status"] in ("completed", "failed"):
            return data
        time.sleep(0.15)
    raise AssertionError(f"Job {job_id} did not finish within {timeout_sec}s")


def test_health_ready_metrics_and_catalog(tmp_path) -> None:
    with _make_test_client(tmp_path) as client:
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"
        assert h.json()["ffmpeg"] is True

        r = client.get("/ready")
        assert r.status_code == 200
        assert r.json()["ready"] is True

        m = client.get("/metrics")
        assert m.status_code == 200
        assert "podcast_jobs_created_total" in m.text

        voices = client.get("/api/voices")
        assert voices.status_code == 200
        assert len(voices.json()) >= 2

        samples = client.get("/api/samples")
        assert samples.status_code == 200
        assert len(samples.json()) >= 2

        preview = client.post(
            "/api/preprocess/preview",
            json={"text": "โมเดล v2.1 เร็วขึ้น 5.3x ลด VRAM 40%–70% (SIM >= 0.89)", "max_chunk_chars": 120},
        )
        assert preview.status_code == 200
        body = preview.json()
        assert body["stats"]["chunk_count"] >= 1
        assert "5.3 เท่า" in body["normalized_text"]


def test_text_job_end_to_end_resynth_and_delete(tmp_path) -> None:
    with _make_test_client(tmp_path) as client:
        create_resp = client.post(
            "/api/jobs/text",
            json={
                "text": SAMPLE_DOCUMENTS[0].text,
                "source_name": "tts-distillation.txt",
                "config": {
                    "mode": "duo",
                    "style": "conversational",
                    "length": "quick",
                    "llm_provider": "local_extractive",
                    "llm_api_key": "super-secret-must-not-persist",
                    "add_intro_outro": True,
                },
            },
        )
        assert create_resp.status_code == 202
        job_id = create_resp.json()["id"]
        # Ensure BYOK key is never persisted or returned
        assert "super-secret-must-not-persist" not in create_resp.text

        completed = _wait_for_job_completion(client, job_id)
        assert completed["status"] == "completed", f"Job failed: {completed.get('error')}"
        assert completed["audio_duration_sec"] > 2.0
        assert completed["audio_size_bytes"] > 5000
        assert completed["metrics"]["real_time_factor"] > 0
        assert len(completed["script_turns"]) >= 4

        # Verify monotonic timestamps across all turns for synced transcript player
        prev_end = 0.0
        for turn in completed["script_turns"]:
            assert turn["start_sec"] is not None and turn["end_sec"] is not None
            assert turn["start_sec"] >= prev_end - 0.01
            assert turn["end_sec"] > turn["start_sec"]
            prev_end = turn["end_sec"]

        # Verify audio download returns real MP3 data
        audio_resp = client.get(f"/api/jobs/{job_id}/audio")
        assert audio_resp.status_code == 200
        assert audio_resp.headers["content-type"].startswith("audio/mpeg")
        assert len(audio_resp.content) == completed["audio_size_bytes"]

        # Verify script exports
        md_resp = client.get(f"/api/jobs/{job_id}/script?format=md")
        assert md_resp.status_code == 200
        assert completed["title"] in md_resp.text

        json_resp = client.get(f"/api/jobs/{job_id}/script?format=json")
        assert json_resp.status_code == 200
        assert len(json_resp.json()["turns"]) == len(completed["script_turns"])

        # Verify edited script re-synthesis creates a new completed job
        edited_turns = completed["script_turns"][:2]
        edited_turns[0]["raw_text"] = "ทดสอบแก้ไขสคริปต์และสังเคราะห์เสียงใหม่เร็วขึ้น 2.5x"
        resynth_resp = client.post(
            f"/api/jobs/{job_id}/resynthesize",
            json={"title": "Edited Test Episode", "turns": edited_turns, "speaking_rate": 1.1},
        )
        assert resynth_resp.status_code == 202
        resynth_id = resynth_resp.json()["id"]
        resynth_done = _wait_for_job_completion(client, resynth_id)
        assert resynth_done["status"] == "completed"
        assert "2.5 เท่า" in resynth_done["script_turns"][0]["tts_text"]

        # Verify listing & deletion
        listed = client.get("/api/jobs")
        assert listed.status_code == 200
        assert len(listed.json()) == 2

        del_resp = client.delete(f"/api/jobs/{job_id}")
        assert del_resp.status_code == 204
        assert client.get(f"/api/jobs/{job_id}").status_code == 404


def test_pdf_upload_job_end_to_end(tmp_path) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (50, 80),
        "Docker Multi-Stage Builds and Redis Async Workers\n"
        "Using FastAPI with Redis ARQ reduces API latency to < 45ms and scales audio generation.",
        fontsize=12,
    )
    pdf_bytes = doc.tobytes()
    doc.close()

    with _make_test_client(tmp_path) as client:
        resp = client.post(
            "/api/jobs/pdf",
            files={"file": ("devops-notes.pdf", pdf_bytes, "application/pdf")},
            data={
                "config_json": json.dumps(
                    {"mode": "solo", "style": "academic", "length": "quick", "add_intro_outro": False}
                )
            },
        )
        assert resp.status_code == 202
        job_id = resp.json()["id"]
        done = _wait_for_job_completion(client, job_id)
        assert done["status"] == "completed", done.get("error")
        assert done["source_type"] == "pdf"
        assert done["metrics"]["source_pages"] == 1
        assert done["audio_duration_sec"] > 1.0


def test_pdf_upload_rejects_non_pdf(tmp_path) -> None:
    with _make_test_client(tmp_path) as client:
        resp = client.post(
            "/api/jobs/pdf",
            files={"file": ("fake.pdf", b"NOT A REAL PDF FILE", "application/pdf")},
            data={"config_json": "{}"},
        )
        assert resp.status_code == 400


def test_sse_events_stream_reports_terminal_status(tmp_path) -> None:
    with _make_test_client(tmp_path) as client:
        create_resp = client.post(
            "/api/jobs/text",
            json={
                "text": SAMPLE_DOCUMENTS[1].text,
                "source_name": "devops-lecture.txt",
                "config": {"mode": "solo", "length": "quick", "add_intro_outro": False},
            },
        )
        assert create_resp.status_code == 202
        job_id = create_resp.json()["id"]

        events: list[dict] = []
        with client.stream("GET", f"/api/jobs/{job_id}/events") as stream:
            assert stream.status_code == 200
            for line in stream.iter_lines():
                if line.startswith("data: "):
                    evt = json.loads(line[6:])
                    events.append(evt)
                    if evt["status"] in ("completed", "failed"):
                        break

        assert len(events) >= 1
        assert events[-1]["status"] == "completed"
        assert events[-1]["progress"] == 100


def test_validation_errors_are_readable_and_never_echo_the_api_key(tmp_path) -> None:
    with _make_test_client(tmp_path) as client:
        responses = [
            client.post("/api/jobs/text", json={"config": {"llm_api_key": "user-secret"}}),
            client.post(
                "/api/jobs/pdf",
                files={"file": ("a.pdf", b"%PDF-1.4", "application/pdf")},
                data={"config_json": '{"llm_api_key": "user-secret",'},
            ),
        ]
    for resp in responses:
        assert resp.status_code == 422
        assert isinstance(resp.json()["detail"], str)
        assert "user-secret" not in resp.text
    assert "text" in responses[0].json()["detail"]


def test_public_base_url_overrides_the_request_host_in_rss_links(tmp_path) -> None:
    settings = Settings(
        data_dir=tmp_path, tts_engine="mock", public_base_url="https://pod.example/"
    )
    with TestClient(create_app(settings=settings)) as client:
        assert client.get("/api/rss/info").json()["feed_url"] == "https://pod.example/api/rss.xml"
        assert 'href="https://pod.example/api/rss.xml"' in client.get("/api/rss.xml").text

    settings = Settings(data_dir=tmp_path, tts_engine="mock", public_base_url="")
    with TestClient(create_app(settings=settings)) as client:
        assert client.get("/api/rss/info").json()["feed_url"] == "http://testserver/api/rss.xml"


def test_only_final_files_stay_on_disk(tmp_path) -> None:
    jobs_dir = tmp_path / "data" / "jobs"
    with _make_test_client(tmp_path) as client:
        job_id = client.post(
            "/api/jobs/text",
            json={"text": SAMPLE_DOCUMENTS[1].text, "config": {"mode": "solo", "length": "quick"}},
        ).json()["id"]
        assert _wait_for_job_completion(client, job_id)["status"] == "completed"
        # The job is reported complete just before its working files are removed.
        deadline = time.monotonic() + 5
        expected = ["podcast.mp3", "script.json", "script.md"]
        while time.monotonic() < deadline:
            left = sorted(p.name for p in (jobs_dir / job_id).iterdir())
            if left == expected:
                break
            time.sleep(0.05)
        assert left == expected

        rejected = client.post(
            "/api/jobs/multi-pdf",
            files=[
                ("files", ("ok.pdf", b"%PDF-1.4 ok", "application/pdf")),
                ("files", ("bad.pdf", b"not a pdf", "application/pdf")),
            ],
        )
        assert rejected.status_code == 400
        assert [p.name for p in jobs_dir.iterdir()] == [job_id]
