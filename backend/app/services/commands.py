"""The one way to run ffmpeg and other programs, so that a cancelled or timed-out job stops what it started."""

from __future__ import annotations

import asyncio


async def run_command(*cmd: str, stdin: bytes | None = None) -> tuple[int | None, bytes, bytes]:
    """Return the exit code, stdout and stderr."""
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.PIPE if stdin is not None else None,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await proc.communicate(stdin)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.communicate()  # not wait(): that can hang while output is left in the pipes
    return proc.returncode, stdout, stderr
