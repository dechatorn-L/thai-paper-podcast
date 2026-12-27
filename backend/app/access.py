"""Optional password for the whole app (HTTP Basic), for servers that are reachable from the internet."""

from __future__ import annotations

import hmac
import logging
import re
from base64 import b64decode
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from app.config import Settings

logger = logging.getLogger(__name__)

_OPEN_PATHS = {"/health", "/ready"}  # probes, no episode content
_FEED_PATH_RE = re.compile(r"/api/rss(\.xml|/[^/]+\.xml)")
_AUDIO_PATH_RE = re.compile(r"/api/jobs/[^/]+/audio")


def same_secret(supplied: str, expected: str) -> bool:
    return hmac.compare_digest(supplied.encode(), expected.encode())


def _basic_password(header: str) -> str:
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic":
        return ""
    try:
        return b64decode(encoded).decode().partition(":")[2]
    except ValueError:  # bad base64 or bad UTF-8
        return ""


def _is_allowed(request: Request, cfg: Settings) -> bool:
    # Not request.url.path: that is rebuilt from the Host header, which the caller controls.
    path = request.scope["path"]
    if path in _OPEN_PATHS:
        return True
    # Prometheus asks the API directly. A request that came through a proxy is somebody outside.
    if path == "/metrics" and "x-forwarded-for" not in request.headers:
        return True
    if same_secret(_basic_password(request.headers.get("authorization", "")), cfg.app_password):
        return True
    if not cfg.rss_feed_token:
        return False
    # Podcast apps know only the feed token. The feed routes check it themselves.
    if _FEED_PATH_RE.fullmatch(path):
        return True
    return bool(_AUDIO_PATH_RE.fullmatch(path)) and same_secret(
        request.query_params.get("token", ""), cfg.rss_feed_token
    )


def install_password_gate(app: FastAPI, cfg: Settings) -> None:
    """Ask for APP_PASSWORD on every request. Does nothing while it is unset, as in local use."""
    if not cfg.app_password:
        if cfg.app_env == "production":
            logger.warning(
                "APP_PASSWORD is not set: anyone who can reach this server can read and delete every episode"
            )
        return

    @app.middleware("http")
    async def _require_password(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if _is_allowed(request, cfg):
            return await call_next(request)
        return JSONResponse(
            status_code=401,
            content={"detail": "ต้องใส่รหัสผ่านก่อนใช้งาน"},
            headers={"WWW-Authenticate": 'Basic realm="PodThai Studio", charset="UTF-8"'},
        )
