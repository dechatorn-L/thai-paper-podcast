"""Pluggable storage for audio and job inputs: Local Disk (dev/CI) and S3-compatible (MinIO / Cloudflare R2 / GCS)."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol
from urllib.parse import quote, urlparse

import httpx
from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from app.config import Settings

logger = logging.getLogger(__name__)

_RELAYED_HEADERS = {"content-length", "content-range", "accept-ranges", "etag", "last-modified"}

KEY_SHARE = ".key_share"  # input that unlocks the user's API key, see hide_key() in queue.py

_RETRY_WAITS_SEC = (1.0, 3.0)
_INPUT_MISSING = "ไม่พบไฟล์ต้นฉบับของงานนี้ กรุณาอัปโหลดใหม่อีกครั้ง"


class StorageUnavailable(Exception):
    def __init__(self) -> None:
        super().__init__("ติดต่อที่เก็บไฟล์ (S3) ไม่ได้ กรุณาลองใหม่ หรือตรวจค่า S3_* ของเซิร์ฟเวอร์")


class Storage(Protocol):
    async def store_audio(self, job_id: str, local_file: Path) -> str: ...

    # Inputs are what the API hands to the worker for one job: uploaded PDFs and the key share.
    async def store_input(self, job_id: str, name: str, data: bytes) -> None: ...
    async def read_input(self, job_id: str, name: str) -> bytes: ...
    async def delete_inputs(self, job_id: str) -> None: ...


class LocalDiskStorage:
    """Default zero-dependency local filesystem storage."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def store_audio(self, job_id: str, local_file: Path) -> str:
        return str(local_file)

    async def store_input(self, job_id: str, name: str, data: bytes) -> None:
        path = self.settings.jobs_dir / job_id / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o600)
        await asyncio.to_thread(path.write_bytes, data)

    async def read_input(self, job_id: str, name: str) -> bytes:
        try:
            return await asyncio.to_thread((self.settings.jobs_dir / job_id / name).read_bytes)
        except FileNotFoundError:
            raise FileNotFoundError(_INPUT_MISSING) from None

    async def delete_inputs(self, job_id: str) -> None:
        """Only the key share must go now. The PDFs stay in the job folder until the episode is deleted."""
        (self.settings.jobs_dir / job_id / KEY_SHARE).unlink(missing_ok=True)


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _sigv4_sign(
    *,
    secret_key: str,
    date_stamp: str,
    region: str,
    amz_date: str,
    credential_scope: str,
    canonical_request: str,
) -> str:
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    k_date = _hmac_sha256(f"AWS4{secret_key}".encode(), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, "s3")
    k_signing = _hmac_sha256(k_service, "aws4_request")
    return hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()


def _sign_s3_v4_headers(
    *,
    method: str,
    url: str,
    region: str,
    access_key: str,
    secret_key: str,
    payload_sha256: str,
    content_type: str = "audio/mpeg",
    now: datetime | None = None,
) -> dict[str, str]:
    """Pure-Python AWS Signature Version 4 header signer for S3 / MinIO / Cloudflare R2."""
    ts = now or datetime.now(UTC)
    amz_date, date_stamp = ts.strftime("%Y%m%dT%H%M%SZ"), ts.strftime("%Y%m%d")
    credential_scope = f"{date_stamp}/{region}/s3/aws4_request"

    parsed = urlparse(url)
    canonical_uri = quote(parsed.path or "/", safe="/-_.~")
    canonical_query = parsed.query  # callers write it encoded and sorted by name, as S3 expects
    canonical_headers = (
        f"content-type:{content_type}\n"
        f"host:{parsed.netloc}\n"
        f"x-amz-content-sha256:{payload_sha256}\n"
        f"x-amz-date:{amz_date}\n"
    )
    signed_headers = "content-type;host;x-amz-content-sha256;x-amz-date"
    canonical_request = "\n".join(
        [method, canonical_uri, canonical_query, canonical_headers, signed_headers, payload_sha256]
    )
    signature = _sigv4_sign(
        secret_key=secret_key,
        date_stamp=date_stamp,
        region=region,
        amz_date=amz_date,
        credential_scope=credential_scope,
        canonical_request=canonical_request,
    )
    return {
        "Content-Type": content_type,
        "x-amz-content-sha256": payload_sha256,
        "x-amz-date": amz_date,
        "Authorization": (
            f"AWS4-HMAC-SHA256 Credential={access_key}/{credential_scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        ),
    }


class _UploadedAudioResponse(StreamingResponse):
    """Relays an S3 reply to the listener, and closes it even when they leave halfway."""

    def __init__(
        self, client: httpx.AsyncClient, upstream: httpx.Response, headers: dict[str, str]
    ) -> None:
        self._client = client
        relayed = {k: v for k, v in upstream.headers.items() if k in _RELAYED_HEADERS}
        super().__init__(
            upstream.aiter_raw(), upstream.status_code, {**relayed, **headers}, "audio/mpeg"
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self._client.aclose()


class S3ObjectStorage:
    """Zero-dependency S3 / MinIO / Cloudflare R2 storage."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _sign(self, method: str, object_path: str, body: bytes = b"") -> tuple[str, dict[str, str]]:
        """Address and signed headers for a request to `bucket/key`."""
        s = self.settings
        url = f"{s.s3_endpoint_url.rstrip('/')}/{object_path}"
        return url, _sign_s3_v4_headers(
            method=method,
            url=url,
            region=s.s3_region,
            access_key=s.s3_access_key_id,
            secret_key=s.s3_secret_access_key,
            payload_sha256=hashlib.sha256(body).hexdigest(),
        )

    async def _send(self, method: str, object_path: str, body: bytes = b"") -> httpx.Response:
        """Send one request, again if S3 fails for a moment. The caller handles a 404, except for uploads."""
        for wait_sec in (*_RETRY_WAITS_SEC, None):
            url, headers = self._sign(method, object_path, body)
            try:
                async with httpx.AsyncClient(timeout=60.0) as client:
                    resp = await client.request(method, url, content=body, headers=headers)
                if method == "PUT" or resp.status_code != httpx.codes.NOT_FOUND:
                    resp.raise_for_status()
                return resp
            except httpx.HTTPError as exc:
                logger.warning("S3 %s %s failed: %s", method, object_path, exc)
                if wait_sec is None:
                    raise StorageUnavailable from exc
                await asyncio.sleep(wait_sec)
        raise AssertionError("unreachable")

    async def store_audio(self, job_id: str, local_file: Path) -> str:
        s = self.settings
        if not s.has_s3_keys:
            logger.warning("S3 storage selected without credentials; keeping local audio file")
            return str(local_file)

        object_path = f"{s.s3_bucket}/episodes/{job_id}/podcast.mp3"
        try:
            await self._send("PUT", object_path, await asyncio.to_thread(local_file.read_bytes))
            return f"s3://{object_path}"
        except StorageUnavailable:
            if s.worker_has_own_disk:
                raise  # the API could not play a file that stays here
            logger.warning("Keeping the audio of job %s on local disk", job_id)
            return str(local_file)

    async def store_input(self, job_id: str, name: str, data: bytes) -> None:
        await self._send("PUT", f"{self.settings.s3_bucket}/inputs/{job_id}/{name}", data)

    async def read_input(self, job_id: str, name: str) -> bytes:
        resp = await self._send("GET", f"{self.settings.s3_bucket}/inputs/{job_id}/{name}")
        if resp.status_code == httpx.codes.NOT_FOUND:
            raise FileNotFoundError(_INPUT_MISSING)
        return resp.content

    async def delete_inputs(self, job_id: str) -> None:
        bucket = self.settings.s3_bucket
        prefix = quote(f"inputs/{job_id}/", safe="")
        listing = await self._send("GET", f"{bucket}?list-type=2&prefix={prefix}")
        for key in re.findall(r"<Key>([^<]+)</Key>", listing.text):
            await self._send("DELETE", f"{bucket}/{key}")

    async def delete_audio(self, stored_ref: str) -> None:
        """Delete an uploaded `s3://` file; raises httpx.HTTPError while the file may still be there."""
        target_url, headers = self._sign("DELETE", stored_ref.removeprefix("s3://"))
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.delete(target_url, headers=headers)
        if resp.status_code != httpx.codes.NOT_FOUND:
            resp.raise_for_status()

    async def open_audio(
        self, stored_ref: str, byte_range: str | None, headers: dict[str, str]
    ) -> StreamingResponse:
        """Stream an uploaded `s3://` file; raises httpx.HTTPError when it cannot be read."""
        target_url, s3_headers = self._sign("GET", stored_ref.removeprefix("s3://"))
        s3_headers["Accept-Encoding"] = "identity"
        if byte_range:
            s3_headers["Range"] = byte_range
        client = httpx.AsyncClient(timeout=30.0)
        try:
            request = client.build_request("GET", target_url, headers=s3_headers)
            upstream = await client.send(request, stream=True)
            if upstream.status_code != httpx.codes.REQUESTED_RANGE_NOT_SATISFIABLE:
                upstream.raise_for_status()
        except BaseException:
            await client.aclose()
            raise
        return _UploadedAudioResponse(client, upstream, headers)

    def public_url(self, stored_ref: str) -> str | None:
        """Where listeners can fetch the file directly, if the owner published the bucket."""
        base = self.settings.s3_public_base_url.rstrip("/")
        return f"{base}/{stored_ref.split('/', 3)[3]}" if base else None


def create_storage(settings: Settings) -> Storage:
    """Where finished audio goes."""
    return S3ObjectStorage(settings) if settings.storage_backend == "s3" else LocalDiskStorage(settings)


def create_input_storage(settings: Settings) -> Storage:
    """Where the API leaves a job's inputs for the worker. On one machine they never need to leave the disk."""
    return S3ObjectStorage(settings) if settings.worker_has_own_disk else LocalDiskStorage(settings)
