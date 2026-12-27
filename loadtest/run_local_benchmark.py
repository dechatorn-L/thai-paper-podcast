"""Reproducible pure-Python concurrent load benchmark for PodThai Studio.

Runs against an in-process FastAPI ASGI app (with real SQLite WAL + FFmpeg mock TTS)
to measure RPS, P50/P95/P99 latency, and end-to-end audio RTF without external dependencies.
"""

from __future__ import annotations

import asyncio
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

import httpx

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.samples import SAMPLE_DOCUMENTS  # noqa: E402


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 2)


async def run_benchmark() -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="podthai-bench-") as tmp:
        settings = Settings(
            data_dir=Path(tmp) / "data",
            database_url="",  # never the real database from .env
            queue_backend="local",
            local_worker_concurrency=4,
            tts_engine="mock",
            tts_concurrency=4,
        )
        app = create_app(settings=settings)

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://bench.local") as client:
                # 1. Benchmark Thai NLP Preprocessor Preview (100 concurrent requests, 20 workers)
                preview_latencies: list[float] = []
                sem = asyncio.Semaphore(20)

                async def _hit_preview() -> None:
                    async with sem:
                        t0 = time.perf_counter()
                        r = await client.post(
                            "/api/preprocess/preview",
                            json={
                                "text": SAMPLE_DOCUMENTS[0].text,
                                "max_chunk_chars": 160,
                                "strip_citations": True,
                            },
                        )
                        assert r.status_code == 200
                        preview_latencies.append((time.perf_counter() - t0) * 1000)

                t_start = time.perf_counter()
                await asyncio.gather(*(_hit_preview() for _ in range(100)))
                preview_wall = time.perf_counter() - t_start

                # 2. Benchmark Concurrent Async Podcast Job Ingestion + Completion (8 concurrent jobs)
                ingest_latencies: list[float] = []
                job_ids: list[str] = []

                async def _submit_job(idx: int) -> None:
                    t0 = time.perf_counter()
                    r = await client.post(
                        "/api/jobs/text",
                        json={
                            "text": SAMPLE_DOCUMENTS[idx % len(SAMPLE_DOCUMENTS)].text,
                            "source_name": f"bench-{idx}.txt",
                            "config": {
                                "mode": "duo" if idx % 2 == 0 else "solo",
                                "length": "quick",
                                "active_recall": idx % 2 == 0,
                                "add_intro_outro": True,
                                "tts_engine": "mock",
                            },
                        },
                    )
                    assert r.status_code == 202
                    ingest_latencies.append((time.perf_counter() - t0) * 1000)
                    job_ids.append(r.json()["id"])

                t_jobs_start = time.perf_counter()
                await asyncio.gather(*(_submit_job(i) for i in range(8)))

                # Wait for all 8 jobs to finish full pipeline (Thai NLP -> Script -> TTS -> FFmpeg -16 LUFS)
                completed_jobs: list[dict[str, object]] = []
                deadline = time.monotonic() + 60.0
                pending = set(job_ids)
                while pending and time.monotonic() < deadline:
                    for jid in list(pending):
                        r = await client.get(f"/api/jobs/{jid}")
                        data = r.json()
                        if data["status"] in ("completed", "failed"):
                            assert data["status"] == "completed", f"Job failed: {data.get('error')}"
                            completed_jobs.append(data)
                            pending.remove(jid)
                    if pending:
                        await asyncio.sleep(0.1)

                jobs_wall = time.perf_counter() - t_jobs_start
                rtfs = [float(j["metrics"]["real_time_factor"]) for j in completed_jobs]  # type: ignore[index]
                total_audio_sec = sum(float(j["audio_duration_sec"]) for j in completed_jobs)  # type: ignore[arg-type]

                return {
                    "preprocess_preview": {
                        "requests": len(preview_latencies),
                        "concurrency": 20,
                        "wall_sec": round(preview_wall, 3),
                        "rps": round(len(preview_latencies) / max(0.001, preview_wall), 1),
                        "p50_ms": _percentile(preview_latencies, 50),
                        "p95_ms": _percentile(preview_latencies, 95),
                        "p99_ms": _percentile(preview_latencies, 99),
                    },
                    "async_podcast_jobs": {
                        "jobs_completed": len(completed_jobs),
                        "worker_concurrency": 4,
                        "ingest_p50_ms": _percentile(ingest_latencies, 50),
                        "ingest_p95_ms": _percentile(ingest_latencies, 95),
                        "e2e_wall_sec": round(jobs_wall, 2),
                        "total_audio_sec": round(total_audio_sec, 2),
                        "avg_rtf": round(statistics.mean(rtfs), 3) if rtfs else 0.0,
                        "max_rtf": round(max(rtfs), 3) if rtfs else 0.0,
                        "audio_minutes_per_wall_minute": round(
                            total_audio_sec / max(0.01, jobs_wall), 2
                        ),
                    },
                }


if __name__ == "__main__":
    summary = asyncio.run(run_benchmark())
    print(json.dumps(summary, indent=2, ensure_ascii=False))
