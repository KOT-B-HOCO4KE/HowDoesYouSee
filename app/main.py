"""FastAPI application: web UI + versioned JSON/multipart API."""

from __future__ import annotations

import base64
import binascii
import io
import json
import logging
import math
import secrets
import threading
import time
import uuid
import warnings
from collections import defaultdict, deque
from typing import Annotated, Any, Literal

import numpy as np
from fastapi import Depends, FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.security import APIKeyHeader
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import Settings, get_static_dir
from .errors import ApiError
from .models import (
    Base64SimulationRequest,
    OutputFormat,
    OutputOptions,
    ResponseFormat,
    SimulationParams,
)
from .optics import compute_optical_state
from .pipeline import ENGINE_VERSION, simulate_rgb
from .presets import PRESETS

logger = logging.getLogger("aperture")

ALLOWED_INPUT_FORMATS = {"JPEG", "PNG", "WEBP", "BMP", "TIFF"}
MIME_TYPES = {"jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
EXTENSIONS = {"jpeg": "jpg", "png": "png", "webp": "webp"}
DISCLAIMER = (
    "Упрощённая образовательная симуляция; не является медицинской диагностикой "
    "и не учитывает индивидуальные особенности зрения."
)

api_key_header = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
    scheme_name="ApiKeyAuth",
    description="Необязательный ключ. Требуется, только если на сервере задан API_KEYS.",
)


def require_api_key(
    request: Request,
    key: Annotated[str | None, Depends(api_key_header)] = None,
) -> None:
    configured: tuple[str, ...] = request.app.state.settings.api_keys
    if not configured:
        return
    if key is None or not any(secrets.compare_digest(key, item) for item in configured):
        raise ApiError(
            401,
            "unauthorized",
            "Требуется корректный ключ API в заголовке X-API-Key.",
            headers={"WWW-Authenticate": "ApiKey"},
        )


def enforce_rate_limit(request: Request) -> None:
    limiter: RateLimiter = request.app.state.rate_limiter
    if limiter.limit <= 0:
        return
    client_host = request.client.host if request.client else "unknown"
    allowed, retry_after = limiter.check(client_host)
    if not allowed:
        raise ApiError(
            429,
            "rate_limit_exceeded",
            "Слишком много запросов. Попробуйте позже.",
            details={"retry_after_seconds": retry_after, "limit_per_minute": limiter.limit},
            headers={"Retry-After": str(retry_after)},
        )


# ---------------------------------------------------------------------------
# Request size pre-check (pure ASGI middleware)
# ---------------------------------------------------------------------------


class RequestSizeLimitMiddleware:
    """Reject obviously oversized API requests before multipart parsing.

    ``UploadFile`` parsing happens before the route handler runs, so checking
    ``Content-Length`` here avoids spooling a huge body to disk only to reject
    it afterwards.  Chunked requests without a length are still bounded by the
    streamed check in ``read_upload_limited`` (multipart) and
    ``decode_base64_image`` (JSON).  Reverse proxies should enforce their own
    ``client_max_body_size`` as the outer layer.
    """

    def __init__(self, app: Any, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") == "http" and scope.get("method") in ("POST", "PUT", "PATCH"):
            path = str(scope.get("path", ""))
            if path.startswith("/api/"):
                content_length: int | None = None
                for name, value in scope.get("headers") or []:
                    if name.lower() == b"content-length":
                        try:
                            content_length = int(value)
                        except (TypeError, ValueError):
                            content_length = None
                        break
                if content_length is not None and content_length > self.max_bytes:
                    limit_mb = round(self.max_bytes / (1024 * 1024), 1)
                    body = json.dumps(
                        {
                            "error": {
                                "code": "request_too_large",
                                "message": f"Тело запроса слишком большое (максимум ≈ {limit_mb} МБ).",
                                "details": {"max_request_bytes": self.max_bytes},
                            }
                        },
                        ensure_ascii=False,
                    ).encode("utf-8")
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 413,
                            "headers": [
                                (b"content-type", b"application/json; charset=utf-8"),
                                (b"content-length", str(len(body)).encode("ascii")),
                                (b"cache-control", b"no-store"),
                            ],
                        }
                    )
                    await send({"type": "http.response.body", "body": body})
                    return
        await self.app(scope, receive, send)


def _max_request_bytes(settings: Settings) -> int:
    # Base64 adds 33 %; leave room for multipart boundaries and form fields.
    return int(settings.max_upload_bytes * 4 / 3) + 512 * 1024


# ---------------------------------------------------------------------------
# Rate limiting (in-process, optional)
# ---------------------------------------------------------------------------


class RateLimiter:
    """Sliding-window limiter keyed by client address.

    Suitable for a single-process deployment or local use.  For multi-worker
    production deployments put a shared limiter (nginx, Redis) in front.
    """

    def __init__(self, limit_per_minute: int) -> None:
        self.limit = limit_per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._last_cleanup = time.monotonic()

    def check(self, key: str) -> tuple[bool, int]:
        if self.limit <= 0:
            return True, 0
        now = time.monotonic()
        window = 60.0
        with self._lock:
            queue = self._hits[key]
            while queue and now - queue[0] >= window:
                queue.popleft()
            if len(queue) >= self.limit:
                retry_after = max(1, int(math.ceil(window - (now - queue[0]))))
                return False, retry_after
            queue.append(now)
            if now - self._last_cleanup > 300.0:
                self._last_cleanup = now
                stale = [k for k, q in self._hits.items() if not q or now - q[-1] >= window]
                for stale_key in stale:
                    if stale_key != key:
                        del self._hits[stale_key]
            return True, 0


# ---------------------------------------------------------------------------
# Image decoding / encoding helpers
# ---------------------------------------------------------------------------


async def read_upload_limited(upload: UploadFile, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            limit_mb = round(max_bytes / (1024 * 1024), 1)
            raise ApiError(
                413,
                "file_too_large",
                f"Файл больше допустимого размера ({limit_mb} МБ).",
                details={"max_upload_bytes": max_bytes},
            )
        chunks.append(chunk)
    if total == 0:
        raise ApiError(400, "empty_file", "Файл изображения пуст.")
    return b"".join(chunks)


def decode_base64_image(value: str, max_bytes: int) -> bytes:
    text = "".join(value.split())
    if text.startswith("data:"):
        header, _, payload = text.partition(",")
        if not payload or ";base64" not in header.lower():
            raise ApiError(400, "invalid_base64", "Ожидается data-URI с base64-содержимым.")
        text = payload
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ApiError(400, "invalid_base64", "Поле image_base64 не является корректным base64.") from exc
    if not data:
        raise ApiError(400, "empty_file", "Изображение пусто.")
    if len(data) > max_bytes:
        limit_mb = round(max_bytes / (1024 * 1024), 1)
        raise ApiError(
            413,
            "file_too_large",
            f"Изображение больше допустимого размера ({limit_mb} МБ).",
            details={"max_upload_bytes": max_bytes},
        )
    return data


def decode_image(data: bytes, settings: Settings, max_dimension: int) -> tuple[Image.Image, dict[str, Any]]:
    """Validate, orient, flatten transparency, convert to RGB and resize."""

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(data))
            source_format = (image.format or "").upper()
            if source_format not in ALLOWED_INPUT_FORMATS:
                raise ApiError(
                    415,
                    "unsupported_image_format",
                    "Поддерживаются JPEG, PNG, WebP, BMP и TIFF.",
                    details={"detected_format": source_format or "unknown"},
                )
            width, height = image.size
            if width < 1 or height < 1:
                raise ApiError(400, "invalid_image", "Изображение имеет некорректные размеры.")
            if width * height > settings.max_input_pixels:
                raise ApiError(
                    413,
                    "too_many_pixels",
                    "Слишком большое изображение по количеству пикселей.",
                    details={"max_input_pixels": settings.max_input_pixels},
                )
            image.load()
            image = ImageOps.exif_transpose(image)
            if getattr(image, "n_frames", 1) > 1:
                image.seek(0)
            has_alpha = image.mode in ("RGBA", "LA", "PA") or (
                image.mode == "P" and "transparency" in image.info
            )
            if has_alpha:
                rgba = image.convert("RGBA")
                background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                image = Image.alpha_composite(background, rgba).convert("RGB")
            else:
                image = image.convert("RGB")
    except ApiError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise ApiError(
            415,
            "unsupported_image",
            "Не удалось распознать изображение. Загрузите JPEG, PNG, WebP, BMP или TIFF.",
        ) from exc
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ApiError(
            413,
            "too_many_pixels",
            "Изображение слишком велико для обработки.",
            details={"max_input_pixels": settings.max_input_pixels},
        ) from exc

    original_width, original_height = image.size
    if max(image.size) > max_dimension:
        scale = max_dimension / float(max(image.size))
        new_size = (
            max(1, int(round(original_width * scale))),
            max(1, int(round(original_height * scale))),
        )
        image = image.resize(new_size, Image.Resampling.LANCZOS)

    info = {
        "source_format": source_format,
        "original_width": original_width,
        "original_height": original_height,
        "processed_width": image.width,
        "processed_height": image.height,
        "bytes": len(data),
    }
    return image, info


def encode_output(rgb: np.ndarray, fmt: str, quality: int) -> tuple[bytes, str, str, str]:
    image = Image.fromarray(rgb, mode="RGB")
    buffer = io.BytesIO()
    if fmt == "jpeg":
        image.save(
            buffer,
            format="JPEG",
            quality=int(quality),
            optimize=True,
            progressive=False,
            subsampling=0 if quality >= 95 else 2,
        )
    elif fmt == "png":
        image.save(buffer, format="PNG", compress_level=6)
    elif fmt == "webp":
        image.save(buffer, format="WEBP", quality=int(quality), method=4)
    else:  # pragma: no cover - guarded by Literal validation
        raise ApiError(422, "validation_error", f"Неизвестный формат вывода: {fmt}")
    return buffer.getvalue(), MIME_TYPES[fmt], fmt, EXTENSIONS[fmt]


def run_simulation(
    data: bytes,
    params: SimulationParams,
    output_format: str,
    quality: int,
    max_dimension: int,
    settings: Settings,
) -> tuple[bytes, str, str, dict[str, Any]]:
    """Decode, simulate and encode one image. Runs in a worker thread."""

    started = time.perf_counter()
    image, info = decode_image(data, settings, max_dimension)
    rgb = np.asarray(image, dtype=np.uint8)
    output_rgb, sim_meta = simulate_rgb(rgb, params)

    actual_format = output_format
    if actual_format == "auto":
        actual_format = "png" if info["source_format"] == "PNG" else "jpeg"
    output_bytes, mime, actual_format, extension = encode_output(output_rgb, actual_format, quality)

    meta: dict[str, Any] = {
        "schema_version": "1.0",
        "engine": ENGINE_VERSION,
        "input": info,
        "output": {
            "format": actual_format,
            "mime_type": mime,
            "width": int(output_rgb.shape[1]),
            "height": int(output_rgb.shape[0]),
            "bytes": len(output_bytes),
            "quality": int(quality) if actual_format in ("jpeg", "webp") else None,
        },
        "params": params.model_dump(mode="json"),
        **sim_meta,
        "processing_ms": round((time.perf_counter() - started) * 1000.0, 1),
        "disclaimer": DISCLAIMER,
    }
    return output_bytes, mime, extension, meta


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------


def _pydantic_error_details(errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    details: list[dict[str, Any]] = []
    for error in errors:
        location = [str(part) for part in error.get("loc", ()) if part not in ("body", "query", "path")]
        details.append(
            {
                "field": ".".join(location) if location else None,
                "message": error.get("msg", "Некорректное значение"),
                "type": error.get("type", "value_error"),
            }
        )
    return details


def _parse_simulation_params(
    params_json: str | None, form_fields: dict[str, Any]
) -> SimulationParams:
    raw: dict[str, Any] = {}
    if params_json is not None and params_json.strip() != "":
        try:
            parsed = json.loads(params_json)
        except json.JSONDecodeError as exc:
            raise ApiError(
                400,
                "invalid_params_json",
                "Поле params должно содержать корректный JSON-объект.",
                details={"position": exc.pos, "reason": exc.msg},
            ) from exc
        if not isinstance(parsed, dict):
            raise ApiError(400, "invalid_params_json", "Поле params должно быть JSON-объектом.")
        raw.update(parsed)
    raw.update({key: value for key, value in form_fields.items() if value is not None})
    try:
        return SimulationParams.model_validate(raw)
    except ValidationError as exc:
        raise ApiError(
            422,
            "validation_error",
            "Некорректные параметры симуляции.",
            details=_pydantic_error_details(exc.errors()),
        ) from exc


def _resolve_max_dimension(requested: int | None, settings: Settings) -> int:
    value = settings.default_max_dimension if requested is None else int(requested)
    if value < settings.min_dimension or value > settings.max_dimension:
        raise ApiError(
            422,
            "validation_error",
            f"max_dimension должен быть в диапазоне {settings.min_dimension}..{settings.max_dimension}.",
            details=[
                {
                    "field": "max_dimension",
                    "message": f"Допустимый диапазон: {settings.min_dimension}..{settings.max_dimension}",
                    "type": "range_error",
                }
            ],
        )
    return value


def _limits_payload(settings: Settings) -> dict[str, Any]:
    return {
        "max_upload_mb": settings.max_upload_mb,
        "max_upload_bytes": settings.max_upload_bytes,
        "max_input_pixels": settings.max_input_pixels,
        "min_dimension": settings.min_dimension,
        "default_max_dimension": settings.default_max_dimension,
        "max_dimension": settings.max_dimension,
        "api_key_required": bool(settings.api_keys),
        "rate_limit_per_minute": settings.rate_limit_per_minute or None,
    }


def _json_simulation_response(
    request_id: str, output_bytes: bytes, mime: str, meta: dict[str, Any]
) -> dict[str, Any]:
    return {
        "request_id": request_id,
        "image": {
            "mime_type": mime,
            "base64": base64.b64encode(output_bytes).decode("ascii"),
            "width": meta["output"]["width"],
            "height": meta["output"]["height"],
            "bytes": len(output_bytes),
        },
        "meta": meta,
    }


# ---------------------------------------------------------------------------
# Application factory
# ---------------------------------------------------------------------------


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    static_dir = get_static_dir()

    app = FastAPI(
        title=settings.app_name,
        version=settings.version,
        description=(
            "HTTP API симулятора зрения «Апертура».\n\n"
            "Отправьте фотографию и параметры рефракции/нарушений зрения — получите "
            "изображение, показывающее, как эту сцену увидит человек, и метаданные расчёта.\n\n"
            "**Два способа вызова:** `multipart/form-data` (`POST /api/v1/simulate`) и JSON "
            "с base64 (`POST /api/v1/simulate/base64`).\n\n"
            "Симуляция является упрощённой образовательной моделью и не заменяет "
            "медицинскую диагностику."
        ),
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        openapi_tags=[
            {"name": "Симуляция", "description": "Обработка изображений."},
            {"name": "Справочники", "description": "Пресеты, параметры, состояние сервиса."},
        ],
        swagger_ui_parameters={
            "docExpansion": "list",
            "defaultModelsExpandDepth": 1,
            "tryItOutEnabled": True,
            "displayRequestDuration": True,
        },
    )
    app.state.settings = settings
    app.state.rate_limiter = RateLimiter(settings.rate_limit_per_minute)

    # --- Middleware -------------------------------------------------------
    # Added before CORS so that CORS stays the outermost layer and its headers
    # are also present on early 413 answers.
    app.add_middleware(RequestSizeLimitMiddleware, max_bytes=_max_request_bytes(settings))

    origins = list(settings.cors_origins)
    allow_all = "*" in origins
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"] if allow_all else origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-API-Key", "Accept"],
        expose_headers=[
            "Content-Disposition",
            "X-Request-Id",
            "X-Processing-Time-Ms",
            "X-Simulation-Meta",
        ],
        max_age=600,
    )

    # --- Exception handlers ----------------------------------------------
    @app.exception_handler(ApiError)
    async def handle_api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.to_dict(),
            headers=exc.headers or None,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        codes = {401: "unauthorized", 403: "forbidden", 404: "not_found", 405: "method_not_allowed"}
        message = exc.detail if isinstance(exc.detail, str) else "Ошибка запроса."
        if exc.status_code == 404:
            message = "Ресурс не найден."
        elif exc.status_code == 405:
            message = "Метод не поддерживается для этого ресурса."
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": codes.get(exc.status_code, "http_error"),
                    "message": message,
                }
            },
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Проверьте параметры запроса.",
                    "details": _pydantic_error_details(list(exc.errors())),
                }
            },
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None) or uuid.uuid4().hex[:12]
        logger.exception("Unhandled error [%s]: %s", request_id, exc)
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "Внутренняя ошибка сервера. Попробуйте ещё раз.",
                    "request_id": request_id,
                }
            },
        )

    # --- Reference endpoints ---------------------------------------------
    @app.get("/api/v1/health", tags=["Справочники"], summary="Проверка доступности сервиса")
    async def health(request: Request) -> dict[str, Any]:
        s: Settings = request.app.state.settings
        return {
            "status": "ok",
            "version": s.version,
            "engine": ENGINE_VERSION,
            "limits": _limits_payload(s),
        }

    @app.get("/api/v1/presets", tags=["Справочники"], summary="Готовые пресеты и параметры по умолчанию")
    async def get_presets(request: Request) -> dict[str, Any]:
        s: Settings = request.app.state.settings
        return {
            "defaults": SimulationParams().model_dump(mode="json"),
            "presets": PRESETS,
            "limits": _limits_payload(s),
        }

    @app.get("/api/v1/parameters", tags=["Справочники"], summary="JSON-схема параметров симуляции")
    async def get_parameters(request: Request) -> dict[str, Any]:
        s: Settings = request.app.state.settings
        return {
            "schema": SimulationParams.model_json_schema(),
            "defaults": SimulationParams().model_dump(mode="json"),
            "output_defaults": OutputOptions().model_dump(mode="json"),
            "limits": _limits_payload(s),
        }

    # --- Simulation endpoints --------------------------------------------
    @app.post(
        "/api/v1/simulate",
        tags=["Симуляция"],
        summary="Симулировать зрение по фотографии (multipart/form-data)",
        response_class=Response,
        responses={
            200: {
                "description": (
                    "По умолчанию (response_format=image) возвращается готовое изображение. "
                    "Метаданные расчёта дублируются в base64url-JSON заголовке X-Simulation-Meta. "
                    "При response_format=json возвращается JSON с base64-изображением и meta."
                ),
                "content": {
                    "image/jpeg": {"schema": {"type": "string", "format": "binary"}},
                    "image/png": {"schema": {"type": "string", "format": "binary"}},
                    "image/webp": {"schema": {"type": "string", "format": "binary"}},
                    "application/json": {
                        "schema": {
                            "type": "object",
                            "properties": {
                                "request_id": {"type": "string"},
                                "image": {
                                    "type": "object",
                                    "properties": {
                                        "mime_type": {"type": "string"},
                                        "base64": {"type": "string"},
                                        "width": {"type": "integer"},
                                        "height": {"type": "integer"},
                                        "bytes": {"type": "integer"},
                                    },
                                },
                                "meta": {"type": "object"},
                            },
                        }
                    },
                },
            }
        },
    )
    async def simulate(
        request: Request,
        image: Annotated[UploadFile, File(description="Фотография: JPEG, PNG, WebP, BMP или TIFF.")],
        params: Annotated[
            str | None,
            Form(
                description=(
                    "JSON-объект с параметрами симуляции (см. /api/v1/parameters). "
                    "Отдельные одноимённые form-поля переопределяют значения из params."
                )
            ),
        ] = None,
        response_format: Annotated[
            ResponseFormat, Form(description="image — вернуть файл; json — вернуть JSON с base64.")
        ] = "image",
        output_format: Annotated[
            OutputFormat, Form(description="Формат результата: auto, jpeg, png, webp.")
        ] = "auto",
        quality: Annotated[int, Form(ge=40, le=100, description="Качество JPEG/WebP, 40..100.")] = 88,
        max_dimension: Annotated[
            int | None,
            Form(ge=256, le=4096, description="Максимальная сторона результата, px."),
        ] = None,
        sphere_d: Annotated[float | None, Form(description="Сфера S, D (−15..+12).")] = None,
        cylinder_d: Annotated[float | None, Form(description="Цилиндр C, D (−6..+6).")] = None,
        axis_deg: Annotated[float | None, Form(description="Ось цилиндра, ° (0..180).")] = None,
        viewing_distance_m: Annotated[
            str | None, Form(description="Расстояние до сцены, м (0.1..20) или 'inf'.")
        ] = None,
        age_years: Annotated[float | None, Form(description="Возраст, лет (6..100).")] = None,
        accommodation_amplitude_d: Annotated[
            float | None, Form(description="Ручной запас аккомодации, D (0..16).")
        ] = None,
        pupil_mm: Annotated[float | None, Form(description="Диаметр зрачка, мм (2..8).")] = None,
        field_of_view_deg: Annotated[
            float | None, Form(description="Горизонтальное поле зрения фото, ° (20..100).")
        ] = None,
        cataract: Annotated[float | None, Form(description="Катаракта, 0..100 %.")] = None,
        cataract_type: Annotated[
            Literal["nuclear", "cortical", "subcapsular"] | None,
            Form(description="Тип катаракты."),
        ] = None,
        glaucoma: Annotated[float | None, Form(description="Сужение поля зрения, 0..100 %.")] = None,
        amd: Annotated[float | None, Form(description="Макулодистрофия, 0..100 %.")] = None,
        floaters: Annotated[
            float | None, Form(description="Плавающие помутнения (мушки), 0..100 %.")
        ] = None,
        color_deficiency: Annotated[
            Literal["none", "protan", "deutan", "tritan"] | None,
            Form(description="Тип нарушения цветовосприятия."),
        ] = None,
        color_deficiency_severity: Annotated[
            float | None, Form(description="Выраженность нарушения цветовосприятия, 0..1.")
        ] = None,
        _auth: Annotated[None, Depends(require_api_key)] = None,
        _rate: Annotated[None, Depends(enforce_rate_limit)] = None,
    ) -> Response:
        s: Settings = request.app.state.settings
        request_id = uuid.uuid4().hex[:12]
        request.state.request_id = request_id

        parsed = _parse_simulation_params(
            params,
            {
                "sphere_d": sphere_d,
                "cylinder_d": cylinder_d,
                "axis_deg": axis_deg,
                "viewing_distance_m": viewing_distance_m,
                "age_years": age_years,
                "accommodation_amplitude_d": accommodation_amplitude_d,
                "pupil_mm": pupil_mm,
                "field_of_view_deg": field_of_view_deg,
                "cataract": cataract,
                "cataract_type": cataract_type,
                "glaucoma": glaucoma,
                "amd": amd,
                "floaters": floaters,
                "color_deficiency": color_deficiency,
                "color_deficiency_severity": color_deficiency_severity,
            },
        )
        limit_px = _resolve_max_dimension(max_dimension, s)
        data = await read_upload_limited(image, s.max_upload_bytes)
        await image.close()

        output_bytes, mime, extension, meta = await run_in_threadpool(
            run_simulation, data, parsed, output_format, quality, limit_px, s
        )
        meta["request_id"] = request_id

        if response_format == "json":
            return JSONResponse(
                content=_json_simulation_response(request_id, output_bytes, mime, meta),
                headers={"Cache-Control": "no-store", "X-Request-Id": request_id},
            )

        meta_header = base64.urlsafe_b64encode(
            json.dumps(meta, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).decode("ascii")
        return Response(
            content=output_bytes,
            media_type=mime,
            headers={
                "Content-Disposition": f'inline; filename="aperture-{request_id}.{extension}"',
                "Cache-Control": "no-store",
                "X-Request-Id": request_id,
                "X-Processing-Time-Ms": str(meta["processing_ms"]),
                "X-Simulation-Meta": meta_header,
            },
        )

    @app.post(
        "/api/v1/simulate/base64",
        tags=["Симуляция"],
        summary="Симулировать зрение по фотографии (JSON + base64)",
        responses={
            200: {
                "description": "JSON с base64-изображением результата и метаданными.",
                "content": {"application/json": {"schema": {"type": "object"}}},
            }
        },
    )
    async def simulate_base64(
        request: Request,
        payload: Base64SimulationRequest,
        _auth: Annotated[None, Depends(require_api_key)] = None,
        _rate: Annotated[None, Depends(enforce_rate_limit)] = None,
    ) -> JSONResponse:
        s: Settings = request.app.state.settings
        request_id = uuid.uuid4().hex[:12]
        request.state.request_id = request_id
        limit_px = _resolve_max_dimension(payload.output.max_dimension, s)
        data = decode_base64_image(payload.image_base64, s.max_upload_bytes)
        output_bytes, mime, _extension, meta = await run_in_threadpool(
            run_simulation,
            data,
            payload.params,
            payload.output.format,
            payload.output.quality,
            limit_px,
            s,
        )
        meta["request_id"] = request_id
        return JSONResponse(
            content=_json_simulation_response(request_id, output_bytes, mime, meta),
            headers={"Cache-Control": "no-store", "X-Request-Id": request_id},
        )

    # --- Static web UI ----------------------------------------------------
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(
            static_dir / "index.html",
            media_type="text/html; charset=utf-8",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> FileResponse:
        return FileResponse(static_dir / "favicon.svg", media_type="image/svg+xml")

    return app


app = create_app()
