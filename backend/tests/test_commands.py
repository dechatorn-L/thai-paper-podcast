"""Child processes (ffmpeg, ffprobe, tesseract, the VoiceStudio CLI) must end with the job that started them."""

import asyncio
import sys

import pytest

from app.services.commands import run_command


async def test_a_cancelled_job_stops_the_program_it_started(tmp_path):
    beat = tmp_path / "beat"
    script = f"import time\nwhile True:\n    open({str(beat)!r}, 'a').write('.')\n    time.sleep(0.02)"
    task = asyncio.create_task(run_command(sys.executable, "-c", script))
    async with asyncio.timeout(20):
        while not beat.exists():
            await asyncio.sleep(0.02)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    written = beat.stat().st_size
    await asyncio.sleep(0.5)
    assert beat.stat().st_size == written, "the program was still running after the job was cancelled"


async def test_a_command_gets_its_input_and_returns_its_output():
    script = "import sys; sys.stdout.write(sys.stdin.read().upper()); sys.stderr.write('note'); sys.exit(3)"
    assert await run_command(sys.executable, "-c", script, stdin=b"thai") == (3, b"THAI", b"note")
