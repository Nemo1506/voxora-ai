"""Typed environment-driven settings for Voxora AI."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _env_bool(key: str, default: bool) -> bool:
    raw = os.getenv(key)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(key: str, default: int) -> int:
    raw = os.getenv(key)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def _env_float(key: str, default: float) -> float:
    raw = os.getenv(key)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw.strip())
    except ValueError:
        return default


DEFAULT_SECRET_KEY = "voxora-ind7-dev-secret-rotate-in-prod-9f8e7d6c"


@dataclass(slots=True)
class Settings:
    app_name: str = "Voxora AI"
    version: str = "1.0.0"
    host: str = "127.0.0.1"
    port: int = 8080
    log_level: str = "INFO"
    secret_key: str = DEFAULT_SECRET_KEY
    db_path: str = "data/voxora.db"
    kb_dir: str = "data/kb"

    # Voice pipeline providers
    stt_provider: str = "whisper"  # whisper | mock
    whisper_model: str = "tiny.en"
    llm_provider: str = "local"  # local | gemini | openai_compat
    gemini_api_key: str = ""
    gemini_model: str = "gemini-4-hydrogen"
    openai_compat_base_url: str = ""
    openai_compat_api_key: str = ""
    openai_compat_model: str = ""
    tts_provider: str = "edge"  # edge | synth
    tts_voice: str = "en-US-AriaNeural"

    # Distributed event bus & worker
    event_bus_backend: str = "sqlite"  # sqlite | redis | kafka
    kafka_bootstrap_servers: str = ""
    redis_url: str = "redis://localhost:6379/0"
    postgres_url: str = ""
    qdrant_url: str = ""
    qdrant_collection: str = "voxora_policies"
    qdrant_api_key: str = ""
    livekit_url: str = ""
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    embedded_worker: bool = True
    worker_poll_s: float = 0.35
    max_event_attempts: int = 3

    # Resilience & security
    cb_failure_threshold: int = 2
    cb_recovery_timeout_s: float = 20.0
    rate_limit_per_min: int = 120
    redact_pii_default: bool = True
    token_ttl_s: int = 86400
    webhook_url: str = ""
    webhook_secret: str = "whsec_ind7_demo"

    @classmethod
    def from_env(cls) -> "Settings":
        """Load settings from environment variables with safe local defaults."""
        _load_dotenv_if_present()
        return cls(
            host=os.getenv("VOXORA_HOST", "127.0.0.1"),
            port=_env_int("VOXORA_PORT", 8080),
            log_level=os.getenv("VOXORA_LOG_LEVEL", "INFO"),
            secret_key=os.getenv("VOXORA_SECRET_KEY", DEFAULT_SECRET_KEY),
            db_path=os.getenv("VOXORA_DB_PATH", "data/voxora.db"),
            kb_dir=os.getenv("VOXORA_KB_DIR", "data/kb"),
            stt_provider=os.getenv("VOXORA_STT_PROVIDER", "whisper").strip().lower(),
            whisper_model=os.getenv("VOXORA_WHISPER_MODEL", "tiny.en").strip(),
            llm_provider=os.getenv("VOXORA_LLM_PROVIDER", "local").strip().lower(),
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=os.getenv("VOXORA_GEMINI_MODEL", "gemini-4-hydrogen").strip(),
            openai_compat_base_url=os.getenv("OPENAI_COMPAT_BASE_URL", "").strip(),
            openai_compat_api_key=os.getenv("OPENAI_COMPAT_API_KEY", "").strip(),
            openai_compat_model=os.getenv("OPENAI_COMPAT_MODEL", "").strip(),
            tts_provider=os.getenv("VOXORA_TTS_PROVIDER", "edge").strip().lower(),
            tts_voice=os.getenv("VOXORA_TTS_VOICE", "en-US-AriaNeural").strip(),
            event_bus_backend=os.getenv("EVENT_BUS_BACKEND", "kafka").strip().lower(),
            kafka_bootstrap_servers=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "").strip(),
            redis_url=os.getenv("REDIS_URL", "").strip(),
            postgres_url=os.getenv("DATABASE_URL", "").strip(),
            qdrant_url=os.getenv("QDRANT_URL", "").strip(),
            qdrant_collection=os.getenv("QDRANT_COLLECTION", "voxora_policies").strip(),
            qdrant_api_key=os.getenv("QDRANT_API_KEY", "").strip(),
            livekit_url=os.getenv("LIVEKIT_URL", "").strip(),
            livekit_api_key=os.getenv("LIVEKIT_API_KEY", "").strip(),
            livekit_api_secret=os.getenv("LIVEKIT_API_SECRET", "").strip(),
            embedded_worker=_env_bool("VOXORA_EMBEDDED_WORKER", True),
            worker_poll_s=_env_float("VOXORA_WORKER_POLL_S", 0.35),
            max_event_attempts=_env_int("VOXORA_MAX_EVENT_ATTEMPTS", 3),
            cb_failure_threshold=_env_int("VOXORA_CB_FAILURE_THRESHOLD", 2),
            cb_recovery_timeout_s=_env_float("VOXORA_CB_RECOVERY_TIMEOUT_S", 20.0),
            rate_limit_per_min=_env_int("VOXORA_RATE_LIMIT_PER_MIN", 120),
            redact_pii_default=_env_bool("VOXORA_REDACT_PII_DEFAULT", True),
            webhook_url=os.getenv("VOXORA_WEBHOOK_URL", "").strip(),
            webhook_secret=os.getenv("VOXORA_WEBHOOK_SECRET", "whsec_ind7_demo").strip(),
        )


def _load_dotenv_if_present(path: str = ".env") -> None:
    env_file = Path(path)
    if not env_file.exists():
        return
    try:
        for line in env_file.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, val = stripped.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val
    except OSError:
        return
