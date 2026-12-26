"""Pluggable object storage abstraction: Local Disk (dev/CI) and S3-compatible (MinIO / Cloudflare R2 / GCS)."""

from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol
from urllib.parse import quote, urlparse

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)


class AudioStorage(Protocol):
    async def store_audio(self, job_id: str, local_file: Path) -> str: ...
    def build_public_url(self, job_id: str, stored_ref: str) -> str: ...


class LocalDiskStorage:
    """Default zero-dependency local filesystem storage."""

    async def store_audio(self, job_id: str, local_file: Path) -> str:
        return str(local_file)

    def build_public_url(self, job_id: str, stored_ref: str) -> str:
        return f"/api/jobs/{job_id}/audio"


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
    canonical_headers = (
        f"content-type:{content_type}\n"
        f"host:{parsed.netloc}\n"
        f"x-amz-content-sha256:{payload_sha256}\n"
        f"x-amz-date:{amz_date}\n"
    )
    signed_headers = "content-type;host;x-amz-content-sha256;x-amz-date"
    canonical_request = "\n".join(
        [method, canonical_uri, "", canonical_headers, signed_headers, payload_sha256]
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


def build_presigned_get_url(
    *,
    endpoint_url: str,
    bucket: str,
    object_key: str,
    region: str,
    access_key: str,
    secret_key: str,
    expires_sec: int = 3600,
    now: datetime | None = None,
) -> str:
    """Generate a SigV4 presigned GET URL for S3 / MinIO / Cloudflare R2 objects."""
    ts = now or datetime.now(UTC)
    amz_date, date_stamp = ts.strftime("%Y%m%dT%H%M%SZ"), ts.strftime("%Y%m%d")
    credential_scope = f"{date_stamp}/{region}/s3/aws4_request"

    parsed = urlparse(f"{endpoint_url.rstrip('/')}/{bucket}/{object_key}")
    canonical_uri = quote(parsed.path, safe="/-_.~")
    query_params = [
        ("X-Amz-Algorithm", "AWS4-HMAC-SHA256"),
        ("X-Amz-Credential", f"{access_key}/{credential_scope}"),
        ("X-Amz-Date", amz_date),
        ("X-Amz-Expires", str(expires_sec)),
        ("X-Amz-SignedHeaders", "host"),
    ]
    canonical_query = "&".join(
        f"{quote(k, safe='')}={quote(v, safe='')}" for k, v in sorted(query_params)
    )
    canonical_request = "\n".join(
        ["GET", canonical_uri, canonical_query, f"host:{parsed.netloc}\n", "host", "UNSIGNED-PAYLOAD"]
    )
    signature = _sigv4_sign(
        secret_key=secret_key,
        date_stamp=date_stamp,
        region=region,
        amz_date=amz_date,
        credential_scope=credential_scope,
        canonical_request=canonical_request,
    )
    return f"{parsed.scheme}://{parsed.netloc}{canonical_uri}?{canonical_query}&X-Amz-Signature={signature}"


class S3ObjectStorage:
    """Zero-dependency S3 / MinIO / Cloudflare R2 audio uploader with local fallback."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def store_audio(self, job_id: str, local_file: Path) -> str:
        s = self.settings
        if not (s.s3_endpoint_url and s.s3_access_key_id and s.s3_secret_access_key):
            logger.warning("S3 storage selected without credentials; keeping local audio file")
            return str(local_file)

        object_key = f"episodes/{job_id}/podcast.mp3"
        target_url = f"{s.s3_endpoint_url.rstrip('/')}/{s.s3_bucket}/{object_key}"
        data = local_file.read_bytes()
        headers = _sign_s3_v4_headers(
            method="PUT",
            url=target_url,
            region=s.s3_region,
            access_key=s.s3_access_key_id,
            secret_key=s.s3_secret_access_key,
            payload_sha256=hashlib.sha256(data).hexdigest(),
        )
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                resp = await client.put(target_url, content=data, headers=headers)
                resp.raise_for_status()
            return f"s3://{s.s3_bucket}/{object_key}"
        except Exception as exc:
            logger.warning("S3 audio upload failed (%s); falling back to local disk path", exc)
            return str(local_file)

    def build_public_url(self, job_id: str, stored_ref: str) -> str:
        if not stored_ref.startswith("s3://"):
            return f"/api/jobs/{job_id}/audio"
        bucket, object_key = stored_ref[5:].split("/", 1)
        s = self.settings
        if s.s3_public_base_url:
            return f"{s.s3_public_base_url.rstrip('/')}/{object_key}"
        if s.s3_endpoint_url and s.s3_access_key_id:
            return build_presigned_get_url(
                endpoint_url=s.s3_endpoint_url,
                bucket=bucket,
                object_key=object_key,
                region=s.s3_region,
                access_key=s.s3_access_key_id,
                secret_key=s.s3_secret_access_key,
            )
        return f"/api/jobs/{job_id}/audio"


def create_storage(settings: Settings) -> AudioStorage:
    return S3ObjectStorage(settings) if settings.storage_backend == "s3" else LocalDiskStorage()
