"""Application settings, loaded from environment variables / .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

try:  # python-dotenv is optional at runtime
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
except Exception:  # pragma: no cover - dotenv is a convenience only
    pass


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_list(name: str, default: str) -> tuple[str, ...]:
    raw = os.getenv(name, default)
    return tuple(part.strip() for part in raw.split(",") if part.strip())


@dataclass(frozen=True)
class Settings:
    """Runtime configuration. Instances are immutable."""

    app_name: str = "Апертура API"
    version: str = "1.0.0"

    # Upload and image limits
    max_upload_bytes: int = 15 * 1024 * 1024
    max_input_pixels: int = 60_000_000
    max_dimension: int = 2560
    default_max_dimension: int = 2048
    min_dimension: int = 256

    # Access control / protection (all optional)
    api_keys: tuple[str, ...] = ()
    rate_limit_per_minute: int = 0
    cors_origins: tuple[str, ...] = ("*",)

    @property
    def max_upload_mb(self) -> float:
        return round(self.max_upload_bytes / (1024 * 1024), 1)

    @classmethod
    def from_env(cls) -> "Settings":
        max_dim = max(256, min(4096, _env_int("MAX_OUTPUT_DIMENSION", 2560)))
        default_dim = max(256, min(max_dim, _env_int("DEFAULT_OUTPUT_DIMENSION", 2048)))
        upload_mb = max(1, _env_int("MAX_UPLOAD_MB", 15))
        return cls(
            max_upload_bytes=upload_mb * 1024 * 1024,
            max_input_pixels=max(1_000_000, _env_int("MAX_INPUT_PIXELS", 60_000_000)),
            max_dimension=max_dim,
            default_max_dimension=default_dim,
            api_keys=_env_list("API_KEYS", ""),
            rate_limit_per_minute=max(0, _env_int("RATE_LIMIT_PER_MINUTE", 0)),
            cors_origins=_env_list("CORS_ORIGINS", "*") or ("*",),
        )


def get_static_dir() -> Path:
    return STATIC_DIR
