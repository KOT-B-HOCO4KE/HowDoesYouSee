"""Image-simulation pipeline.

All spatial light mixing happens in linear-light RGB (the physically correct
space for blur, scatter and absorption).  The pipeline order is:

1. Optical PSF convolution (defocus, astigmatism, diffraction) — optics.py
2. Cataract: absorption/tint, scatter, glare, halos
3. Vitreous floaters: soft moving shadows
4. Glaucoma: irregular constriction of the visual field
5. AMD: central metamorphopsia (warp) and scotoma
6. Colour-vision deficiency (Machado et al., 2009)
7. sRGB encoding

All non-optical effects are deterministic: the same image and parameters
always produce the same result.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy import ndimage
from scipy.signal import fftconvolve

from .models import SimulationParams
from .optics import OpticalState, build_optical_kernel, compute_optical_state

ENGINE_VERSION = "aperture-wave-optics-v1"

# ---------------------------------------------------------------------------
# Colour-space helpers
# ---------------------------------------------------------------------------

_SRGB8 = np.arange(256, dtype=np.float64) / 255.0
_SRGB_TO_LINEAR_LUT = np.where(
    _SRGB8 <= 0.04045,
    _SRGB8 / 12.92,
    np.power((_SRGB8 + 0.055) / 1.055, 2.4),
).astype(np.float32)

_T = np.linspace(0.0, 1.0, 65536, dtype=np.float64)
_LINEAR_TO_SRGB8_LUT = np.clip(
    np.rint(
        np.where(
            _T <= 0.0031308,
            12.92 * _T,
            1.055 * np.power(_T, 1.0 / 2.4) - 0.055,
        )
        * 255.0
    ),
    0,
    255,
).astype(np.uint8)

def srgb_to_linear(rgb_u8: np.ndarray) -> np.ndarray:
    return _SRGB_TO_LINEAR_LUT[rgb_u8]


def linear_to_srgb8(lin: np.ndarray) -> np.ndarray:
    scaled = np.clip(lin, 0.0, 1.0) * 65535.0
    indices = np.rint(scaled).astype(np.uint16)
    return _LINEAR_TO_SRGB8_LUT[indices]


def luminance(lin: np.ndarray) -> np.ndarray:
    return (
        lin[..., 0] * np.float32(0.2126)
        + lin[..., 1] * np.float32(0.7152)
        + lin[..., 2] * np.float32(0.0722)
    )


def smoothstep(
    edge0: float | np.ndarray, edge1: float | np.ndarray, x: np.ndarray | float
) -> np.ndarray | float:
    """Vectorised Hermite smoothstep; edges may be scalars or arrays."""

    denominator = np.asarray(edge1) - np.asarray(edge0)
    denominator = np.where(np.abs(denominator) < 1e-12, 1e-12, denominator)
    t = np.clip((x - edge0) / denominator, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


# ---------------------------------------------------------------------------
# Low-level image helpers
# ---------------------------------------------------------------------------


def _fast_gaussian(arr: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian blur of a 2-D float array; large sigmas use a pyramid."""

    if sigma <= 0.05:
        return arr.astype(np.float32, copy=False)
    arr = np.asarray(arr, dtype=np.float32)
    height, width = arr.shape
    if sigma < 3.5:
        return ndimage.gaussian_filter(arr, sigma=float(sigma), mode="nearest").astype(np.float32)

    factor = int(max(2, sigma / 2.2))
    factor = min(factor, max(1, min(height, width) // 12))
    if factor <= 1:
        return ndimage.gaussian_filter(arr, sigma=float(sigma), mode="nearest").astype(np.float32)

    small_w = max(2, int(round(width / factor)))
    small_h = max(2, int(round(height / factor)))
    small = Image.fromarray(arr, mode="F").resize((small_w, small_h), Image.Resampling.BOX)
    small_arr = np.asarray(small, dtype=np.float32)
    small_arr = ndimage.gaussian_filter(
        small_arr, sigma=float(sigma * small_w / width), mode="nearest"
    ).astype(np.float32)
    up = Image.fromarray(small_arr, mode="F").resize((width, height), Image.Resampling.BICUBIC)
    return np.clip(np.asarray(up, dtype=np.float32), 0.0, None)


def _fast_gaussian_rgb(img: np.ndarray, sigma: float) -> np.ndarray:
    if sigma <= 0.05:
        return img
    return np.stack([_fast_gaussian(img[..., c], sigma) for c in range(3)], axis=-1)


def convolve_reflect(img: np.ndarray, kernel: np.ndarray) -> np.ndarray:
    """Convolve an HxWxC float image with a 2-D kernel using reflect borders."""

    kh, kw = kernel.shape
    if kh == 1 and kw == 1:
        return img
    ry, rx = kh // 2, kw // 2
    height, width = img.shape[:2]
    mode = "reflect" if (ry < height and rx < width) else "edge"
    padded = np.pad(img, ((ry, ry), (rx, rx), (0, 0)), mode=mode)
    out = np.empty_like(img, dtype=np.float32)
    for channel in range(img.shape[2]):
        out[..., channel] = fftconvolve(
            padded[..., channel], kernel, mode="valid"
        ).astype(np.float32, copy=False)
    return out


# ---------------------------------------------------------------------------
# Cataract
# ---------------------------------------------------------------------------

_CATARACT_PROFILES: dict[str, dict[str, Any]] = {
    # Nuclear sclerosis: yellow-brown tint, absorption, generalized haze.
    "nuclear": {
        "trans": (1.0, 0.78, 0.43),
        "absorb": 0.12,
        "blur": 0.0028,
        "scatter": 0.24,
        "fog": 0.055,
        "bloom": 0.22,
        "halo": 0.30,
        "ring": 0.55,
        "center_boost": 0.0,
        "contrast": 0.14,
    },
    # Cortical cataract: halos around lights, glare, mild yellowing.
    "cortical": {
        "trans": (1.0, 0.93, 0.83),
        "absorb": 0.04,
        "blur": 0.0012,
        "scatter": 0.11,
        "fog": 0.03,
        "bloom": 0.34,
        "halo": 0.82,
        "ring": 1.35,
        "center_boost": 0.0,
        "contrast": 0.07,
    },
    # Posterior subcapsular cataract: central veil and strong glare.
    "subcapsular": {
        "trans": (1.0, 0.95, 0.88),
        "absorb": 0.04,
        "blur": 0.0018,
        "scatter": 0.15,
        "fog": 0.045,
        "bloom": 0.50,
        "halo": 0.56,
        "ring": 0.62,
        "center_boost": 1.35,
        "contrast": 0.08,
    },
}


def apply_cataract(img: np.ndarray, severity_100: float, cataract_type: str) -> np.ndarray:
    s = float(np.clip(severity_100 / 100.0, 0.0, 1.0))
    if s <= 0.005:
        return img
    profile = _CATARACT_PROFILES.get(cataract_type, _CATARACT_PROFILES["nuclear"])
    k = s**1.1

    height, width = img.shape[:2]
    mn = float(min(height, width))

    lum = luminance(img)
    mean_lum = float(lum.mean())

    # Bright-light sources for bloom and halos.
    highlights = np.clip((lum - 0.30) / 0.70, 0.0, 1.0)
    highlights = highlights * highlights * (3.0 - 2.0 * highlights)
    bloom_src = _fast_gaussian(highlights, max(1.2, mn * 0.0065))
    halo_src = _fast_gaussian(highlights, max(3.0, mn * 0.026))
    ring_outer = _fast_gaussian(highlights, max(5.0, mn * 0.062))
    ring_inner = _fast_gaussian(highlights, max(4.0, mn * 0.034))
    ring_src = np.clip(ring_outer - 0.9 * ring_inner, 0.0, None)

    # Diffuse scatter integrated over a wider neighbourhood of all light.
    scatter_src = _fast_gaussian(lum, mn * 0.014)
    wide_src = _fast_gaussian(lum, mn * 0.05)

    center_boost = float(profile["center_boost"])
    if center_boost > 0.0:
        xs = np.linspace(-1.0, 1.0, width, dtype=np.float32)[None, :]
        ys = np.linspace(-1.0, 1.0, height, dtype=np.float32)[:, None]
        center_mask = np.exp(-(xs * xs + ys * ys) / (2.0 * 0.34 * 0.34)).astype(np.float32)
        glare_gain = 1.0 + center_boost * k * center_mask
        scatter_gain = 1.0 + 0.4 * center_boost * k * center_mask
    else:
        glare_gain = 1.0
        scatter_gain = 1.0

    # 1) Mild optical softening inside the lens.
    blur_sigma = float(profile["blur"]) * mn * k
    out = _fast_gaussian_rgb(img, blur_sigma) if blur_sigma > 0.35 else img

    # 2) Absorption and yellow-brown tint (linear transmittance).
    trans = np.asarray(profile["trans"], dtype=np.float32)
    mult = 1.0 - k * (1.0 - trans)
    out = out * mult[None, None, :] * np.float32(1.0 - float(profile["absorb"]) * k)

    # 3) Additive intraocular scatter, fog and glare.
    glow_tint = np.array([1.0, 0.94, 0.82], dtype=np.float32)[None, None, :]
    scatter_lum = (
        float(profile["scatter"]) * scatter_src
        + float(profile["fog"]) * (0.45 * wide_src + 0.55 * mean_lum)
    ) * scatter_gain
    glare_lum = (
        float(profile["bloom"]) * bloom_src
        + float(profile["halo"]) * halo_src
        + float(profile["ring"]) * ring_src
    ) * glare_gain
    additive = (k * (scatter_lum + glare_lum))[..., None] * glow_tint
    out = out + additive

    # 4) Gentle contrast compression around the mean (veiling light).
    contrast = float(profile["contrast"]) * k
    if contrast > 0.0:
        lum_out = luminance(out)
        mean_out = float(lum_out.mean())
        # Compress luminance around its mean while keeping chroma ratios stable.
        lum_new = mean_out + (lum_out - mean_out) * np.float32(1.0 - contrast)
        ratio = np.where(lum_out > 1e-4, lum_new / np.maximum(lum_out, 1e-4), 1.0)
        out = out * ratio[..., None]

    return np.clip(out, 0.0, None).astype(np.float32)


# ---------------------------------------------------------------------------
# Floaters
# ---------------------------------------------------------------------------


def apply_floaters(img: np.ndarray, severity_100: float) -> np.ndarray:
    s = float(np.clip(severity_100 / 100.0, 0.0, 1.0))
    if s <= 0.005:
        return img
    height, width = img.shape[:2]
    mn = float(min(height, width))
    scale = mn / 1400.0
    rng = np.random.default_rng(20260417)

    mask_img = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(mask_img)

    def _point(angle: float, radius: float) -> tuple[float, float]:
        return (
            width * 0.5 + math.cos(angle) * radius * mn,
            height * 0.5 + math.sin(angle) * radius * mn * 0.86,
        )

    # Curved translucent strands.
    for i in range(8):
        angle = rng.uniform(0.0, 2.0 * math.pi)
        radius = rng.uniform(0.04, 0.31)
        cx, cy = _point(angle, radius)
        length = rng.uniform(0.055, 0.155) * mn
        direction = rng.uniform(0.0, 2.0 * math.pi)
        dir_x, dir_y = math.cos(direction), math.sin(direction)
        perp_x, perp_y = -dir_y, dir_x
        curve = rng.uniform(-0.34, 0.34) * length
        wave = rng.uniform(0.02, 0.11) * length
        phase = rng.uniform(0.0, 2.0 * math.pi)
        points: list[tuple[float, float]] = []
        segments = 30
        for j in range(segments):
            t = j / (segments - 1)
            along = (t - 0.5) * length
            bend = curve * math.sin(math.pi * t) + wave * math.sin(2.0 * math.pi * t + phase)
            x = cx + dir_x * along + perp_x * bend
            y = cy + dir_y * along + perp_y * bend
            points.append((x, y))
        stroke = max(1, int(round(rng.uniform(1.6, 3.2) * scale)))
        value = int(255 * rng.uniform(0.55, 0.95))
        draw.line(points, fill=value, width=stroke, joint="curve")
        if i % 3 == 0:
            r = stroke * 1.7
            draw.ellipse((points[0][0] - r, points[0][1] - r, points[0][0] + r, points[0][1] + r), fill=value)

    # A few looped/ring-like opacities (Weiss ring fragments).
    for i in range(3):
        angle = rng.uniform(0.0, 2.0 * math.pi)
        radius = rng.uniform(0.10, 0.30)
        cx, cy = _point(angle, radius)
        rx = rng.uniform(0.035, 0.075) * mn
        ry = rx * rng.uniform(0.45, 0.9)
        stroke = max(1, int(round(rng.uniform(1.6, 2.8) * scale)))
        start = rng.uniform(0.0, 360.0)
        extent = rng.uniform(150.0, 290.0)
        draw.arc(
            (cx - rx, cy - ry, cx + rx, cy + ry),
            start=start,
            end=start + extent,
            fill=int(255 * rng.uniform(0.5, 0.8)),
            width=stroke,
        )

    # Soft round condensations.
    for i in range(5):
        angle = rng.uniform(0.0, 2.0 * math.pi)
        radius = rng.uniform(0.04, 0.27)
        cx, cy = _point(angle, radius)
        r = rng.uniform(0.004, 0.011) * mn
        value = int(255 * rng.uniform(0.45, 0.78))
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=value)

    blur_radius = max(1.0, 1.45 * scale)
    mask_img = mask_img.filter(ImageFilter.GaussianBlur(radius=blur_radius))
    mask = np.asarray(mask_img, dtype=np.float32) / 255.0

    lum = luminance(img)
    visibility = 0.46 + 0.54 * smoothstep(0.015, 0.32, lum)
    strength = 0.30 + 0.72 * s
    darkening = np.clip(strength * mask * visibility, 0.0, 0.92)
    out = img * (1.0 - darkening)[..., None] + darkening[..., None] * np.float32(0.012)
    return out.astype(np.float32)


# ---------------------------------------------------------------------------
# Glaucoma (advanced constriction / tunnel vision)
# ---------------------------------------------------------------------------


def _angular_axes(
    height: int, width: int, field_of_view_deg: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    half_h = field_of_view_deg / 2.0
    half_v = half_h * height / width
    xs = np.linspace(-half_h, half_h, width, dtype=np.float32)[None, :]
    ys = np.linspace(-half_v, half_v, height, dtype=np.float32)[:, None]
    x2d, y2d = np.meshgrid(
        np.linspace(-half_h, half_h, width, dtype=np.float32),
        np.linspace(-half_v, half_v, height, dtype=np.float32),
    )
    return xs, ys, x2d, y2d


def apply_glaucoma(img: np.ndarray, severity_100: float, field_of_view_deg: float) -> np.ndarray:
    s = float(np.clip(severity_100 / 100.0, 0.0, 1.0))
    if s <= 0.01:
        return img
    height, width = img.shape[:2]
    mn = float(min(height, width))

    xs, ys, x2d, y2d = _angular_axes(height, width, field_of_view_deg)
    r2 = xs * xs + ys * ys
    radius = np.sqrt(r2)
    theta = np.arctan2(y2d, x2d)
    corner = float(math.hypot(float(xs.max()), float(ys.max())))

    keep_min = min(5.2, corner * 0.35)
    keep = keep_min + (corner - keep_min) * (1.0 - s) ** 1.55

    # Irregular, slightly arcuate border of the residual visual field.
    noise = (
        0.55 * np.sin(3.0 * theta + 0.7)
        + 0.28 * np.sin(5.0 * theta - 1.2)
        + 0.17 * np.sin(8.0 * theta + 2.0)
    )
    # A gentle superior-temporal indentation, reminiscent of arcuate loss.
    notch = np.exp(-((np.angle(np.exp(1j * (theta - 1.05)))) ** 2) / 0.055)
    edge = keep * (1.0 + 0.085 * noise) - (0.9 + 1.6 * s) * notch * s
    edge = np.maximum(edge, keep_min * 0.45)
    softness = max(1.0, 0.10 * keep + 0.8)

    field = 1.0 - smoothstep(edge, edge + softness, radius)
    field = np.clip(field, 0.0, 1.0).astype(np.float32)

    # Outside the preserved island the brain receives only a dark, blurred
    # impression rather than a pure black hole (closer to patient reports).
    lum = luminance(img)
    ghost_lum = _fast_gaussian(lum, mn * 0.028)
    ghost = 0.012 + 0.075 * ghost_lum + 0.006 * float(lum.mean())
    ghost_rgb = ghost[..., None] * np.array([1.0, 0.97, 0.90], dtype=np.float32)[None, None, :]

    field3 = field[..., None]
    out = img * field3 + ghost_rgb * (1.0 - field3)
    return out.astype(np.float32)


# ---------------------------------------------------------------------------
# Age-related macular degeneration (metamorphopsia + central scotoma)
# ---------------------------------------------------------------------------


def apply_amd(img: np.ndarray, severity_100: float, field_of_view_deg: float) -> np.ndarray:
    s = float(np.clip(severity_100 / 100.0, 0.0, 1.0))
    if s <= 0.01:
        return img
    height, width = img.shape[:2]
    mn = float(min(height, width))

    xs, ys, x2d, y2d = _angular_axes(height, width, field_of_view_deg)
    radius = np.sqrt(xs * xs + ys * ys)
    theta = np.arctan2(y2d, x2d)
    px_per_deg = width / field_of_view_deg

    # 1) Metamorphopsia: smooth wavy displacement around fixation.
    sigma_w = 1.8 + 4.2 * s
    period = 1.75 + 0.35 * s
    amp_deg = 0.05 + 0.58 * s**1.15
    gauss = np.exp(-(radius * radius) / (sigma_w * sigma_w)).astype(np.float32)
    two_pi = 2.0 * np.pi
    disp_x = amp_deg * gauss * (
        np.sin(two_pi * y2d / period + 0.7)
        + 0.45 * np.sin(two_pi * (x2d + y2d) / (period * 0.62) - 0.4)
        + 0.25 * np.sin(two_pi * 2.0 * y2d / period + 1.3)
    )
    disp_y = amp_deg * gauss * (
        np.sin(two_pi * x2d / period - 0.8)
        + 0.45 * np.sin(two_pi * (x2d - y2d) / (period * 0.62) + 1.1)
        + 0.25 * np.sin(two_pi * 2.0 * x2d / period - 0.2)
    )

    rows = np.arange(height, dtype=np.float32)[:, None]
    cols = np.arange(width, dtype=np.float32)[None, :]
    warped = np.empty_like(img)
    for channel in range(3):
        warped[..., channel] = ndimage.map_coordinates(
            img[..., channel],
            [rows + disp_y * px_per_deg, cols + disp_x * px_per_deg],
            order=1,
            mode="nearest",
            prefilter=False,
        )
    del disp_x, disp_y, gauss

    # 2) Central loss of detail: low-pass version of the warped image.
    blur_sigma = mn * (0.004 + 0.021 * s)
    soft = _fast_gaussian_rgb(warped, blur_sigma)

    # 3) Irregular central scotoma.
    scot_radius = 0.30 + 6.4 * s**1.3  # degrees
    irregular = (
        1.0
        + 0.14 * np.sin(3.0 * theta + 0.4)
        + 0.09 * np.sin(5.0 * theta - 1.1)
        + 0.06 * np.sin(2.0 * theta + 2.2)
    )
    edge = scot_radius * irregular
    edge_w = 0.35 + 0.95 * s
    scotoma = 1.0 - smoothstep(edge - 0.5 * edge_w, edge + 0.5 * edge_w, radius)
    scotoma = np.clip(scotoma, 0.0, 1.0).astype(np.float32)
    halo = 1.0 - smoothstep(edge * 0.86, edge + 1.6 * edge_w, radius)
    halo = (0.42 * halo).astype(np.float32)
    opacity = np.float32(min(1.0, 0.6 + 0.4 * s))

    # Foveal image: blurred, desaturated, darkened; not a pure black circle.
    soft_lum = luminance(soft)
    gray = np.repeat(soft_lum[..., None], 3, axis=2)
    desat = 0.32 * soft + 0.68 * gray
    darken = 0.46 - 0.22 * s
    fill = desat * np.float32(darken) + np.float32(0.022 + 0.02 * (1.0 - s))

    base = warped * (1.0 - halo[..., None]) + soft * halo[..., None]
    alpha = (scotoma * opacity)[..., None]
    out = base * (1.0 - alpha) + fill * alpha
    return np.clip(out, 0.0, None).astype(np.float32)


# ---------------------------------------------------------------------------
# Colour-vision deficiency (Machado, Oliveira & Fernandes, 2009)
# ---------------------------------------------------------------------------

# Matrices apply to linear RGB.  Severity 0.5 and 1.0 (dichromacy) are from
# Table 1 of the paper; intermediate severities are interpolated piecewise.
_CVD_HALF: dict[str, np.ndarray] = {
    "protan": np.array(
        [
            [0.458064, 0.679578, -0.137642],
            [0.092785, 0.846313, 0.060902],
            [-0.007494, -0.016807, 1.024301],
        ],
        dtype=np.float64,
    ),
    "deutan": np.array(
        [
            [0.547494, 0.607765, -0.155259],
            [0.181692, 0.781742, 0.036566],
            [-0.010410, 0.027275, 0.983136],
        ],
        dtype=np.float64,
    ),
    "tritan": np.array(
        [
            [1.017277, 0.027029, -0.044306],
            [-0.006113, 0.958479, 0.047634],
            [0.006379, 0.248708, 0.744913],
        ],
        dtype=np.float64,
    ),
}
_CVD_FULL: dict[str, np.ndarray] = {
    "protan": np.array(
        [
            [0.152286, 1.052583, -0.204868],
            [0.114503, 0.786281, 0.099216],
            [-0.003882, -0.048116, 1.051998],
        ],
        dtype=np.float64,
    ),
    "deutan": np.array(
        [
            [0.367322, 0.860646, -0.227968],
            [0.280085, 0.672501, 0.047413],
            [-0.011820, 0.042940, 0.968881],
        ],
        dtype=np.float64,
    ),
    "tritan": np.array(
        [
            [1.255528, -0.076749, -0.178779],
            [-0.078411, 0.930809, 0.147602],
            [0.004733, 0.691367, 0.303900],
        ],
        dtype=np.float64,
    ),
}


def apply_color_deficiency(img: np.ndarray, kind: str, severity: float) -> np.ndarray:
    s = float(np.clip(severity, 0.0, 1.0))
    if kind == "none" or s <= 0.001 or kind not in _CVD_HALF:
        return img
    identity = np.eye(3, dtype=np.float64)
    if s <= 0.5:
        matrix = identity + (_CVD_HALF[kind] - identity) * (s / 0.5)
    else:
        matrix = _CVD_HALF[kind] + (_CVD_FULL[kind] - _CVD_HALF[kind]) * ((s - 0.5) / 0.5)
    matrix32 = matrix.astype(np.float32)
    height, width = img.shape[:2]
    flat = img.reshape(-1, 3)
    out = flat @ matrix32.T
    return out.reshape(height, width, 3)


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def _has_non_optical_effects(params: SimulationParams) -> bool:
    return bool(
        params.cataract > 0.01
        or params.glaucoma > 0.01
        or params.amd > 0.01
        or params.floaters > 0.01
        or (params.color_deficiency != "none" and params.color_deficiency_severity > 0.001)
    )


def _effects_meta(params: SimulationParams) -> dict[str, Any]:
    return {
        "cataract": {"severity": params.cataract, "type": params.cataract_type},
        "glaucoma": {"severity": params.glaucoma},
        "amd": {"severity": params.amd},
        "floaters": {"severity": params.floaters},
        "color_deficiency": {
            "type": params.color_deficiency,
            "severity": params.color_deficiency_severity,
        },
    }


def simulate_rgb(rgb: np.ndarray, params: SimulationParams) -> tuple[np.ndarray, dict[str, Any]]:
    """Apply the full simulation to an HxWx3 uint8 sRGB image.

    Returns ``(output_rgb_uint8, meta)`` where meta has ``optics``, ``effects``
    and ``processing_notes`` keys.
    """

    height, width = rgb.shape[:2]
    state: OpticalState = compute_optical_state(params)
    pixel_angle = math.radians(params.field_of_view_deg) / float(width)

    non_optical = _has_non_optical_effects(params)
    if state.is_optically_neutral and not non_optical:
        meta = {
            "optics": {
                **state.as_dict(),
                "psf_model": "identity",
                "psf_grid": [1, 1],
                "psf_angle_per_pixel_rad": None,
                "kernel_size_px": [1, 1],
                "pixel_angle_rad": pixel_angle,
                "pupil_mm": params.pupil_mm,
            },
            "effects": {"applied": [], **_effects_meta(params)},
        }
        return rgb.copy(), meta

    kernel, kernel_info = build_optical_kernel(state, params, pixel_angle)
    lin = srgb_to_linear(rgb)
    applied: list[str] = []

    if not state.is_optically_neutral:
        applied.append("optics")
    if kernel.size > 1:
        lin = convolve_reflect(lin, kernel)

    if params.cataract > 0.01:
        lin = apply_cataract(lin, params.cataract, params.cataract_type)
        applied.append("cataract")
    if params.floaters > 0.01:
        lin = apply_floaters(lin, params.floaters)
        applied.append("floaters")
    if params.glaucoma > 0.01:
        lin = apply_glaucoma(lin, params.glaucoma, params.field_of_view_deg)
        applied.append("glaucoma")
    if params.amd > 0.01:
        lin = apply_amd(lin, params.amd, params.field_of_view_deg)
        applied.append("amd")
    if params.color_deficiency != "none" and params.color_deficiency_severity > 0.001:
        lin = apply_color_deficiency(lin, params.color_deficiency, params.color_deficiency_severity)
        applied.append("color_deficiency")

    output = linear_to_srgb8(lin)
    meta = {
        "optics": {
            **state.as_dict(),
            **kernel_info,
        },
        "effects": {"applied": applied, **_effects_meta(params)},
    }
    return output, meta
