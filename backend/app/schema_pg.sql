-- PostgreSQL production schema for PodThai Studio (mirrors SQLite WAL schema)

CREATE TABLE IF NOT EXISTS jobs (
    id VARCHAR(32) PRIMARY KEY,
    title TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_type VARCHAR(24) NOT NULL,
    status VARCHAR(24) NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0,
    stage_message TEXT NOT NULL DEFAULT '',
    error TEXT,
    config_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    source_excerpt TEXT NOT NULL DEFAULT '',
    preprocess_summary_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    preprocess_chunks_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    script_turns_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    audio_path TEXT,
    audio_duration_sec DOUBLE PRECISION,
    audio_size_bytes BIGINT,
    metrics_json JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_jobs_created_at ON jobs (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs (status);

CREATE TABLE IF NOT EXISTS pronunciation_rules (
    id VARCHAR(32) PRIMARY KEY,
    term TEXT NOT NULL UNIQUE,
    reading TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
