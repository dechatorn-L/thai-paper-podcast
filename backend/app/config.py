from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

import httpx
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    host: str = "0.0.0.0"
    port: int = 8000
    data_dir: Path = Path("./data")
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000"
    public_base_url: str = ""  # Empty = use the address the request came in on

    # One password for the whole app (HTTP Basic, any user name). Empty = open, for local use only.
    app_password: str = ""

    # Empty = SQLite file in data_dir. postgresql://user:password@host:5432/name = PostgreSQL.
    database_url: str = ""

    # Queue settings
    queue_backend: Literal["local", "redis"] = "local"
    redis_url: str = "redis://localhost:6379/0"
    local_worker_concurrency: int = 2
    worker_metrics_port: int = 9100  # /metrics of the ARQ worker process; 0 = off

    # TTS settings (Edge Neural, Local VoiceStudio / VoxCPM2 GPU, or Offline Mock)
    tts_engine: Literal["edge", "voicestudio", "mock"] = "edge"
    tts_concurrency: int = 3
    default_host_a_voice: str = "en-US-AvaMultilingualNeural"
    default_host_b_voice: str = "th-TH-NiwatNeural"

    # Local VoiceStudio (openbmb/VoxCPM2 Apache-2.0 Thai 48kHz GPU TTS)
    voicestudio_url: str = "http://localhost:3900"
    voicestudio_engine: str = "voxcpm2"
    voicestudio_cli_fallback: bool = True
    voicestudio_host_a_voice: str = "Taokon TK"
    voicestudio_host_b_voice: str = "Demo Voice"
    voicestudio_timeout_sec: float = 420.0

    # LLM settings
    llm_provider: Literal["local_extractive", "gemini", "openai_compatible"] = "local_extractive"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-6-luna"
    # Where users may point their own key in production, as scheme://host[:port]. Other envs allow any host.
    llm_allowed_origins: str = "https://api.openai.com,https://api.groq.com,https://openrouter.ai"

    # Object Storage settings (local disk default; S3 / MinIO / Cloudflare R2 / GCS S3-interop)
    storage_backend: Literal["local", "s3"] = "local"
    s3_endpoint_url: str = ""
    s3_bucket: str = "podthai-audio"
    s3_region: str = "auto"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    s3_public_base_url: str = ""

    @property
    def has_s3_keys(self) -> bool:
        return bool(self.s3_endpoint_url and self.s3_access_key_id and self.s3_secret_access_key)

    @property
    def worker_has_own_disk(self) -> bool:
        """With Redis and S3 the worker may be on another machine: files reach it, and come back, through S3."""
        return self.queue_backend == "redis" and self.storage_backend == "s3" and self.has_s3_keys

    # Private Podcast RSS Feed
    rss_feed_token: str = ""

    # Limits
    max_upload_mb: int = 20
    max_multi_pdf_files: int = 5
    max_input_chars: int = 120_000
    max_pdf_pages: int = 0  # per file, 0 = no limit
    max_jobs_per_hour_per_ip: int = 0  # 0 = no limit

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def allows_llm_base_url(self, url: str | None) -> bool:
        """Keep a public server from being told to send requests into its own private network."""
        if self.app_env != "production" or not url:
            return True
        try:
            parsed = httpx.URL(url.strip())
        except httpx.InvalidURL:
            return False
        origin = f"{parsed.scheme}://{parsed.netloc.decode('ascii')}"
        return origin in {o.strip().rstrip("/") for o in self.llm_allowed_origins.split(",")}

    @property
    def db_path(self) -> Path:
        return self.data_dir / "podcast_studio.db"

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.jobs_dir.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings
