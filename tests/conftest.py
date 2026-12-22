from __future__ import annotations

import base64
import io
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def png_bytes(width: int = 640, height: int = 480, mode: str = "RGB", pattern: bool = True) -> bytes:
    """Create a deterministic, detailed test image."""

    if pattern:
        image = Image.new("RGB", (width, height), (232, 226, 213))
        draw = ImageDraw.Draw(image)
        for y in range(0, height, max(1, height // 8)):
            color = (28 + (y * 3) % 180, 70, 120 - (y % 60))
            draw.rectangle((0, y, width, y + max(1, height // 16)), fill=color)
        draw.rectangle(
            (width // 6, height // 5, width // 2, height // 2),
            fill=(228, 87, 46),
            outline=(19, 32, 28),
            width=max(2, width // 120),
        )
        draw.ellipse(
            (width // 2, height // 3, width - width // 8, height - height // 6),
            fill=(30, 107, 99),
            outline=(255, 255, 250),
            width=max(2, width // 120),
        )
        draw.line((0, height - 1, width - 1, 0), fill=(255, 255, 255), width=max(2, width // 100))
        if mode == "RGBA":
            image = image.convert("RGBA")
        return _encode(image, "PNG")

    color = (255, 255, 255) if mode == "RGB" else (255, 255, 255, 0)
    image = Image.new(mode, (width, height), color)
    return _encode(image, "PNG")


def jpeg_bytes(width: int = 640, height: int = 480, color: tuple[int, int, int] = (240, 238, 230)) -> bytes:
    image = Image.new("RGB", (width, height), color)
    draw = ImageDraw.Draw(image)
    draw.rectangle((width // 4, height // 4, 3 * width // 4, 3 * height // 4), fill=(30, 40, 50))
    draw.ellipse((width // 3, height // 3, width // 2, height // 2), fill=(228, 87, 46))
    return _encode(image, "JPEG", quality=92)


def _encode(image: Image.Image, fmt: str, **kwargs) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=fmt, **kwargs)
    return buffer.getvalue()


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


@pytest.fixture
def settings() -> Settings:
    return Settings(
        max_upload_bytes=2 * 1024 * 1024,
        max_input_pixels=30_000_000,
        max_dimension=1280,
        default_max_dimension=1024,
    )


@pytest.fixture
def client(settings: Settings):
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client
