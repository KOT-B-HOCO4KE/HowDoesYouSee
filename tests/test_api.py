from __future__ import annotations

import base64
import io
import json

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.main import create_app
from app.models import SimulationParams
from tests.conftest import b64, jpeg_bytes, png_bytes


def decode_meta_header(value: str) -> dict:
    padded = value + "=" * (-len(value) % 4)
    return json.loads(base64.urlsafe_b64decode(padded))


def multipart(image: bytes, name: str = "photo.png", mime: str = "image/png", **data):
    files = {"image": (name, image, mime)}
    return files, {key: str(value) for key, value in data.items() if value is not None}


# ---------------------------------------------------------------------------
# Reference endpoints
# ---------------------------------------------------------------------------


def test_health(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["engine"] == "aperture-wave-optics-v1"
    assert body["limits"]["max_dimension"] == 1280
    assert body["limits"]["api_key_required"] is False


def test_presets_cover_all_effects_and_validate(client):
    response = client.get("/api/v1/presets")
    assert response.status_code == 200
    body = response.json()
    ids = [item["id"] for item in body["presets"]]
    assert ids == [
        "normal",
        "myopia",
        "hyperopia",
        "astigmatism",
        "presbyopia",
        "cataract",
        "glaucoma",
        "amd",
        "floaters",
        "color",
    ]
    for preset in body["presets"]:
        parsed = SimulationParams.model_validate(preset["params"])
        assert parsed is not None
        assert preset["title"] and preset["note"]
    by_id = {item["id"]: SimulationParams.model_validate(item["params"]) for item in body["presets"]}
    assert by_id["myopia"].sphere_d == -3.0
    assert by_id["hyperopia"].sphere_d == 3.0 and by_id["hyperopia"].age_years == 60.0
    assert by_id["astigmatism"].cylinder_d == -2.0 and by_id["astigmatism"].axis_deg == 180.0
    assert by_id["presbyopia"].viewing_distance_m == 0.4
    assert by_id["cataract"].cataract == 70.0
    assert by_id["glaucoma"].glaucoma == 70.0
    assert by_id["amd"].amd == 65.0
    assert by_id["floaters"].floaters == 70.0
    assert by_id["color"].color_deficiency == "deutan"
    # Every preset is a complete parameter set, not a partial override.
    assert set(by_id["normal"].model_dump()) == set(body["defaults"])


def test_parameters_schema(client):
    response = client.get("/api/v1/parameters")
    assert response.status_code == 200
    body = response.json()
    assert "schema" in body and "properties" in body["schema"]
    assert "sphere_d" in body["schema"]["properties"]
    assert body["defaults"]["pupil_mm"] == 4.0
    assert body["output_defaults"]["quality"] == 88


def test_openapi_and_docs(client):
    openapi = client.get("/openapi.json")
    assert openapi.status_code == 200
    schema = openapi.json()
    assert "/api/v1/simulate" in schema["paths"]
    assert "/api/v1/simulate/base64" in schema["paths"]
    assert "ApiKeyAuth" in schema["components"]["securitySchemes"]
    assert client.get("/docs").status_code == 200
    assert client.get("/").status_code == 200


def test_unknown_route_and_wrong_method_use_error_envelope(client):
    missing = client.get("/api/v1/does-not-exist")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"

    wrong_method = client.get("/api/v1/simulate")
    assert wrong_method.status_code == 405
    assert wrong_method.json()["error"]["code"] == "method_not_allowed"


# ---------------------------------------------------------------------------
# Simulation: multipart
# ---------------------------------------------------------------------------


def test_simulate_returns_image_and_meta_header(client):
    image = png_bytes(640, 480)
    files, data = multipart(
        image,
        params=json.dumps({"sphere_d": -3.0, "cylinder_d": -1.5, "axis_deg": 180.0}),
        output_format="jpeg",
        quality=86,
        max_dimension=300,
    )
    response = client.post("/api/v1/simulate", files=files, data=data)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert "inline; filename=" in response.headers["content-disposition"]
    assert response.headers["cache-control"] == "no-store"

    rendered = Image.open(io.BytesIO(response.content))
    assert rendered.format == "JPEG"
    assert rendered.size == (300, 225)

    meta = decode_meta_header(response.headers["x-simulation-meta"])
    assert meta["request_id"] == response.headers["x-request-id"]
    assert meta["engine"] == "aperture-wave-optics-v1"
    assert meta["params"]["sphere_d"] == -3.0
    assert meta["params"]["cylinder_d"] == -1.5
    assert meta["optics"]["residual_axis_meridian_d"] == pytest.approx(3.0)
    assert meta["optics"]["residual_perp_meridian_d"] == pytest.approx(4.5)
    assert meta["optics"]["psf_model"] == "wave"
    assert meta["optics"]["kernel_size_px"][0] >= 3
    assert meta["effects"]["applied"] == ["optics"]
    assert meta["output"]["width"] == 300 and meta["output"]["height"] == 225
    assert meta["output"]["bytes"] == len(response.content)
    assert meta["input"]["source_format"] == "PNG"
    assert meta["input"]["original_width"] == 640
    assert meta["processing_ms"] > 0
    assert "не является медицинской диагностикой" in meta["disclaimer"]
    assert float(response.headers["x-processing-time-ms"]) > 0


def test_simulate_json_response_with_base64_image(client):
    image = jpeg_bytes(640, 480)
    files, data = multipart(
        image,
        name="photo.jpg",
        mime="image/jpeg",
        params=json.dumps({"sphere_d": -2.0, "pupil_mm": 5.0}),
        response_format="json",
        output_format="png",
        max_dimension=400,
    )
    response = client.post("/api/v1/simulate", files=files, data=data)
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"request_id", "image", "meta"}
    assert payload["image"]["mime_type"] == "image/png"
    assert payload["image"]["width"] == 400 and payload["image"]["height"] == 300
    decoded = base64.b64decode(payload["image"]["base64"])
    assert decoded.startswith(b"\x89PNG\r\n\x1a\n")
    assert payload["image"]["bytes"] == len(decoded)
    assert payload["meta"]["params"]["sphere_d"] == -2.0
    assert payload["meta"]["optics"]["residual_axis_meridian_d"] == pytest.approx(2.0)
    assert payload["meta"]["request_id"] == payload["request_id"]
    assert Image.open(io.BytesIO(decoded)).size == (400, 300)


def test_form_fields_override_params_json(client):
    files, data = multipart(
        png_bytes(160, 120, pattern=False),
        params=json.dumps({"sphere_d": -1.0, "pupil_mm": 5.0}),
        sphere_d=-4.0,
        cylinder_d=-1.0,
        axis_deg=90.0,
        viewing_distance_m="inf",
        response_format="json",
        output_format="jpeg",
    )
    response = client.post("/api/v1/simulate", files=files, data=data)
    assert response.status_code == 200
    meta = response.json()["meta"]
    assert meta["params"]["sphere_d"] == -4.0
    assert meta["params"]["cylinder_d"] == -1.0
    assert meta["params"]["axis_deg"] == 90.0
    assert meta["params"]["pupil_mm"] == 5.0  # kept from JSON
    assert meta["params"]["viewing_distance_m"] is None
    assert meta["optics"]["residual_axis_meridian_d"] == pytest.approx(4.0)
    assert meta["optics"]["residual_perp_meridian_d"] == pytest.approx(5.0)


def test_output_format_auto_and_webp(client):
    jpeg = jpeg_bytes(160, 120)
    files, data = multipart(jpeg, name="photo.jpg", mime="image/jpeg", output_format="auto")
    response = client.post("/api/v1/simulate", files=files, data=data)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"

    files, data = multipart(png_bytes(160, 120), output_format="auto")
    response = client.post("/api/v1/simulate", files=files, data=data)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content.startswith(b"\x89PNG")

    files, data = multipart(jpeg, name="photo.jpg", mime="image/jpeg", output_format="webp", quality=80)
    response = client.post("/api/v1/simulate", files=files, data=data)
    # WebP is optional in Pillow builds; our wheel supports it.
    if response.status_code == 200:
        assert response.headers["content-type"] == "image/webp"
        assert Image.open(io.BytesIO(response.content)).format == "WEBP"
    else:  # pragma: no cover - only on Pillow builds without WebP
        assert response.status_code == 500


def test_rgba_png_is_flattened_on_white(client):
    files, data = multipart(
        png_bytes(160, 120, pattern=False, mode="RGBA"),
        params=json.dumps({"sphere_d": -1.0}),
        output_format="png",
    )
    response = client.post("/api/v1/simulate", files=files, data=data)
    assert response.status_code == 200
    image = Image.open(io.BytesIO(response.content)).convert("RGB")
    assert image.getpixel((80, 60))[0] > 245  # transparent area became white


def test_tiny_image_and_every_preset_work(client):
    tiny = png_bytes(48, 32, pattern=True)
    response = client.get("/api/v1/presets")
    for preset in response.json()["presets"]:
        files, data = multipart(
            tiny,
            params=json.dumps(preset["params"]),
            response_format="json",
            output_format="jpeg",
            max_dimension=256,
        )
        result = client.post("/api/v1/simulate", files=files, data=data)
        assert result.status_code == 200, (preset["id"], result.text)
        payload = result.json()
        assert payload["image"]["base64"]
        assert payload["meta"]["output"]["width"] == 48
        assert payload["meta"]["output"]["height"] == 32


# ---------------------------------------------------------------------------
# Simulation: JSON + base64
# ---------------------------------------------------------------------------


def test_base64_endpoint_accepts_data_uri(client):
    image = png_bytes(320, 240)
    payload = {
        "image_base64": "data:image/png;base64," + b64(image),
        "params": {"sphere_d": -2.0, "cataract": 20.0},
        "output": {"format": "jpeg", "quality": 81, "max_dimension": 256},
    }
    response = client.post("/api/v1/simulate/base64", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["image"]["mime_type"] == "image/jpeg"
    assert body["image"]["width"] == 256 and body["image"]["height"] == 192
    assert body["meta"]["output"]["quality"] == 81
    assert body["meta"]["params"]["cataract"] == 20.0
    assert body["meta"]["effects"]["applied"] == ["optics", "cataract"]
    decoded = base64.b64decode(body["image"]["base64"])
    assert Image.open(io.BytesIO(decoded)).format == "JPEG"
    assert "x-request-id" in response.headers


def test_base64_endpoint_defaults(client):
    response = client.post("/api/v1/simulate/base64", json={"image_base64": b64(png_bytes(96, 72, pattern=False))})
    assert response.status_code == 200
    body = response.json()
    assert body["meta"]["params"]["sphere_d"] == 0.0
    assert body["meta"]["effects"]["applied"] == []
    assert body["image"]["mime_type"] == "image/png"  # auto -> PNG for PNG input


@pytest.mark.parametrize("value", ["", "not-base64!!!", "data:image/png,plain", "abc"])
def test_base64_endpoint_rejects_invalid_input(client, value):
    response = client.post("/api/v1/simulate/base64", json={"image_base64": value})
    assert response.status_code in (400, 422)
    body = response.json()
    assert "error" in body
    assert body["error"]["code"] in {"invalid_base64", "empty_file", "validation_error"}


# ---------------------------------------------------------------------------
# Error handling and validation
# ---------------------------------------------------------------------------


def test_invalid_image_returns_415(client):
    files, data = multipart(b"this is definitely not an image", name="fake.jpg", mime="image/jpeg")
    response = client.post("/api/v1/simulate", files=files, data=data)
    assert response.status_code == 415
    error = response.json()["error"]
    assert error["code"] == "unsupported_image"


def test_svg_upload_is_rejected(client):
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    files, data = multipart(svg, name="x.svg", mime="image/svg+xml")
    response = client.post("/api/v1/simulate", files=files, data=data)
    assert response.status_code == 415
    assert response.json()["error"]["code"] in {"unsupported_image_format", "unsupported_image"}


def test_empty_file_returns_400(client):
    files, data = multipart(b"", name="empty.jpg", mime="image/jpeg")
    response = client.post("/api/v1/simulate", files=files, data=data)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "empty_file"


def test_out_of_range_json_param_returns_422_envelope(client):
    files, data = multipart(
        png_bytes(64, 48, pattern=False),
        params=json.dumps({"sphere_d": -99.0}),
    )
    response = client.post("/api/v1/simulate", files=files, data=data)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"][0]["field"] == "sphere_d"


def test_unknown_field_is_forbidden(client):
    files, data = multipart(
        png_bytes(64, 48, pattern=False),
        params=json.dumps({"sphere_d": -1.0, "laser": True}),
    )
    response = client.post("/api/v1/simulate", files=files, data=data)
    assert response.status_code == 422
    details = response.json()["error"]["details"]
    assert any(item["type"] == "extra_forbidden" for item in details)


@pytest.mark.parametrize(
    "raw,expected_status,code",
    [
        ("{not json", 400, "invalid_params_json"),
        ("[1, 2, 3]", 400, "invalid_params_json"),
    ],
)
def test_malformed_params_json(client, raw, expected_status, code):
    files, data = multipart(png_bytes(64, 48, pattern=False), params=raw)
    response = client.post("/api/v1/simulate", files=files, data=data)
    assert response.status_code == expected_status
    assert response.json()["error"]["code"] == code


def test_fastapi_form_validation_errors_use_envelope(client):
    files, data = multipart(png_bytes(64, 48, pattern=False), sphere_d="not-a-number")
    response = client.post("/api/v1/simulate", files=files, data=data)
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert any(item["field"] == "sphere_d" for item in body["error"]["details"])


def test_missing_image_uses_envelope(client):
    response = client.post("/api/v1/simulate", data={"sphere_d": "-1"})
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["details"]


def test_max_dimension_above_server_limit_is_rejected(client):
    files, data = multipart(png_bytes(64, 48, pattern=False), max_dimension=2000)
    response = client.post("/api/v1/simulate", files=files, data=data)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"][0]["field"] == "max_dimension"


def test_max_dimension_outside_hard_limits(client):
    files, data = multipart(png_bytes(64, 48, pattern=False), max_dimension=100)
    response = client.post("/api/v1/simulate", files=files, data=data)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_viewing_distance_accepts_inf_string(client):
    files, data = multipart(
        png_bytes(64, 48, pattern=False),
        viewing_distance_m="inf",
        response_format="json",
        output_format="jpeg",
    )
    response = client.post("/api/v1/simulate", files=files, data=data)
    assert response.status_code == 200
    assert response.json()["meta"]["params"]["viewing_distance_m"] is None


# ---------------------------------------------------------------------------
# Limits, authentication, rate limiting, CORS
# ---------------------------------------------------------------------------


def test_upload_size_limit_returns_413():
    settings = Settings(
        max_upload_bytes=2048,
        max_dimension=512,
        default_max_dimension=512,
        max_input_pixels=10_000_000,
    )
    with TestClient(create_app(settings)) as client:
        files, data = multipart(b"x" * 5000, name="big.jpg", mime="image/jpeg")
        response = client.post("/api/v1/simulate", files=files, data=data)
        assert response.status_code == 413
        error = response.json()["error"]
        assert error["code"] == "file_too_large"
        assert error["details"]["max_upload_bytes"] == 2048


def test_oversized_request_is_rejected_before_parsing():
    settings = Settings(max_upload_bytes=2048, max_dimension=512, default_max_dimension=512)
    with TestClient(create_app(settings)) as client:
        oversized_body = b"x" * 700_000
        response = client.post(
            "/api/v1/simulate/base64",
            content=oversized_body,
            headers={"Content-Type": "application/json", "Origin": "https://example.org"},
        )
        assert response.status_code == 413
        error = response.json()["error"]
        assert error["code"] == "request_too_large"
        assert error["details"]["max_request_bytes"] < len(oversized_body)
        # CORS stays outermost and decorates the early rejection too.
        assert response.headers.get("access-control-allow-origin") == "*"


def test_api_key_protection():
    settings = Settings(api_keys=("top-secret", "second-key"), max_dimension=512, default_max_dimension=512)
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/v1/health").status_code == 200
        files, data = multipart(png_bytes(64, 48, pattern=False))
        unauthorized = client.post("/api/v1/simulate", files=files, data=data)
        assert unauthorized.status_code == 401
        assert unauthorized.json()["error"]["code"] == "unauthorized"
        assert "www-authenticate" in unauthorized.headers

        wrong = client.post("/api/v1/simulate", files=files, data=data, headers={"X-API-Key": "nope"})
        assert wrong.status_code == 401

        allowed = client.post("/api/v1/simulate", files=files, data=data, headers={"X-API-Key": "top-secret"})
        assert allowed.status_code == 200

        base_payload = {"image_base64": b64(png_bytes(64, 48, pattern=False))}
        assert client.post("/api/v1/simulate/base64", json=base_payload).status_code == 401
        assert (
            client.post(
                "/api/v1/simulate/base64", json=base_payload, headers={"X-API-Key": "second-key"}
            ).status_code
            == 200
        )


def test_rate_limit_returns_429_with_retry_after():
    settings = Settings(rate_limit_per_minute=2, max_dimension=512, default_max_dimension=512)
    with TestClient(create_app(settings)) as client:
        tiny = png_bytes(64, 48, pattern=False)
        for _ in range(2):
            files, data = multipart(tiny)
            assert client.post("/api/v1/simulate", files=files, data=data).status_code == 200

        files, data = multipart(tiny)
        limited = client.post("/api/v1/simulate", files=files, data=data)
        assert limited.status_code == 429
        error = limited.json()["error"]
        assert error["code"] == "rate_limit_exceeded"
        assert int(limited.headers["retry-after"]) >= 1
        assert error["details"]["limit_per_minute"] == 2
        # Health endpoint is not rate-limited.
        assert client.get("/api/v1/health").status_code == 200


def test_cors_preflight(client):
    response = client.options(
        "/api/v1/simulate",
        headers={
            "Origin": "https://example.org",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type, x-api-key",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "*"
    assert "POST" in response.headers.get("access-control-allow-methods", "")
