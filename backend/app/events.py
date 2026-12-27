"""Live job progress between processes: workers publish it to Redis, the API passes it on to its SSE streams."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from typing import Any

from arq.connections import ArqRedis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

EVENTS_CHANNEL = "podthai:events"
PUBLISH_TIMEOUT_SEC = 1
IDLE_PING_SEC = 30  # some networks silently drop a connection that stays quiet for minutes
RECONNECT_WAIT_SEC = 5


async def publish_progress(redis: ArqRedis, event: dict[str, Any]) -> None:
    """Best effort. The database already has this progress, and SSE streams look there too."""
    try:
        async with asyncio.timeout(PUBLISH_TIMEOUT_SEC):
            await redis.publish(EVENTS_CHANNEL, json.dumps(event))
    except (RedisError, OSError) as exc:
        logger.warning("Could not publish progress of job %s: %s", event["job_id"], type(exc).__name__)


async def relay_progress(redis: ArqRedis, broadcast: Callable[[dict[str, Any]], None]) -> None:
    """Pass on the progress of every job, over one connection however many people watch. Runs until cancelled."""
    while True:
        try:
            async with redis.pubsub() as pubsub:
                await pubsub.subscribe(EVENTS_CHANNEL)
                while True:
                    message = await pubsub.get_message(timeout=IDLE_PING_SEC)
                    if message is None:
                        await pubsub.ping()
                    elif message["type"] == "message":
                        broadcast(json.loads(message["data"]))
        except Exception as exc:
            logger.warning("Live progress is interrupted, reconnecting to Redis: %s", type(exc).__name__)
            await asyncio.sleep(RECONNECT_WAIT_SEC)
