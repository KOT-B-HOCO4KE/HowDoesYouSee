"""Wave-optics model of defocus, astigmatism and accommodation.

The eye is represented as a circular pupil with a quadratic wavefront error.
Defocus and astigmatism give a wavefront optical path difference (OPD, metres)

    W(x, y) = 0.5 * (E1 * u^2 + E2 * v^2)

where ``u`` lies along the cylinder axis, ``v`` is perpendicular to it, and
``E1`` / ``E2`` are the residual vergence errors (dioptres) in the two
principal meridians.  The incoherent point-spread function is obtained from
the squared magnitude of the Fourier transform of the complex pupil function.
Three wavelengths are averaged to mimic white light and suppress coherent
ringing.  The PSF is then resampled onto the angular pixel grid of the photo
and used as a convolution kernel.

References
----------
* Krueger, Oliveira Neto & Kronbauer (SIBGRAPI 2016); UFRGS thesis
  "Simulating Accommodation and Low-Order Aberrations of the Human Eye using
  Wave Optics and Light-Gathering Trees" (wave-optics PSF from S/C/axis).
* Vincent, Marin & Legras, Optom. Vis. Sci. 98(1), 2021 (accommodation to the
  circle of least confusion in combined defocus/astigmatism simulations).
* Hofstetter (1950): mean accommodative amplitude ~ 18.5 - 0.3 * age.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from PIL import Image
from scipy import fft as sp_fft
from scipy import ndimage

from .models import SimulationParams

# Effective photopic wavelengths (metres) and weights.  All share the same
# angular grid, so their PSFs can be summed directly.
WAVELENGTHS: tuple[tuple[float, float], ...] = (
    (460e-9, 0.22),
    (550e-9, 0.56),
    (640e-9, 0.22),
)
REF_WAVELENGTH = 550e-9
SUPPORT_MARGIN_AIRY = 26.0  # extra diffraction margin on each side, Airy radii
MIN_PUPIL_SAMPLES = 72  # minimum samples across the pupil diameter
MIN_PSF_GRID = 160
# Above this FFT grid the wave PSF becomes slow while diffraction is already
# negligible compared with the huge geometric blur; an analytic uniform
# ellipse (the geometric-optics PSF of a spherocylindrical error) is used.
WAVE_PSF_MAX_GRID = 1800


def accommodation_amplitude(age_years: float) -> float:
    """Age-based mean accommodative amplitude in dioptres (Hofstetter)."""

    return float(np.clip(18.5 - 0.3 * age_years, 0.0, 16.0))


@dataclass(frozen=True)
class OpticalState:
    """Result of the paraxial/accommodation calculation."""

    spherical_equivalent_d: float
    target_vergence_d: float
    required_accommodation_d: float
    accommodation_amplitude_d: float
    accommodation_used_d: float
    residual_axis_d: float
    residual_perp_d: float
    residual_spherical_equivalent_d: float
    residual_astigmatism_d: float
    max_residual_power_d: float
    is_optically_neutral: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "spherical_equivalent_d": round(self.spherical_equivalent_d, 4),
            "target_vergence_d": round(self.target_vergence_d, 4),
            "required_accommodation_d": round(self.required_accommodation_d, 4),
            "accommodation_amplitude_d": round(self.accommodation_amplitude_d, 4),
            "accommodation_used_d": round(self.accommodation_used_d, 4),
            "residual_axis_meridian_d": round(self.residual_axis_d, 4),
            "residual_perp_meridian_d": round(self.residual_perp_d, 4),
            "residual_spherical_equivalent_d": round(self.residual_spherical_equivalent_d, 4),
            "residual_astigmatism_d": round(self.residual_astigmatism_d, 4),
            "max_residual_power_d": round(self.max_residual_power_d, 4),
        }


def compute_optical_state(params: SimulationParams) -> OpticalState:
    """Compute residual vergence in both principal meridians.

    Sign convention: positive residual = the eye has too much converging power
    for this target (focus in front of the retina); negative = too little.

    With a spectacle prescription (S, C, axis), the eye's excess power is
    ``-S`` along the axis and ``-(S + C)`` perpendicular to it.  A target at
    distance ``d`` has vergence demand ``L = 1/d`` and accommodation ``A`` adds
    plus power.  Hence

        E_axis = -S - L + A
        E_perp = -(S + C) - L + A

    The eye accommodates towards the circle of least confusion, which requires
    ``A_req = S + C/2 + L``, clamped to ``[0, A_max]``.  In terms of the
    accommodation shortfall ``delta = A_req - A_used``:

        E_axis = -delta + C/2
        E_perp = -delta - C/2
    """

    s = params.sphere_d
    c = params.cylinder_d
    distance = params.viewing_distance_m
    target_vergence = 0.0 if distance is None else 1.0 / distance

    amplitude = (
        params.accommodation_amplitude_d
        if params.accommodation_amplitude_d is not None
        else accommodation_amplitude(params.age_years)
    )

    spherical_equivalent = s + 0.5 * c
    required = spherical_equivalent + target_vergence
    used = float(np.clip(required, 0.0, amplitude))
    delta = required - used

    residual_axis = -delta + 0.5 * c
    residual_perp = -delta - 0.5 * c
    max_power = max(abs(residual_axis), abs(residual_perp))
    neutral = max_power < 1e-9

    return OpticalState(
        spherical_equivalent_d=spherical_equivalent,
        target_vergence_d=target_vergence,
        required_accommodation_d=required,
        accommodation_amplitude_d=float(amplitude),
        accommodation_used_d=used,
        residual_axis_d=residual_axis,
        residual_perp_d=residual_perp,
        residual_spherical_equivalent_d=0.5 * (residual_axis + residual_perp),
        residual_astigmatism_d=residual_axis - residual_perp,
        max_residual_power_d=float(max_power),
        is_optically_neutral=neutral,
    )


@dataclass(frozen=True)
class PsfResult:
    """A sampled PSF and the metadata needed to turn it into a kernel."""

    psf: np.ndarray  # (N, N) float32, centred at (N // 2, N // 2), sums to 1
    grid: int
    delta_theta_rad: float  # angular sampling of the PSF grid, rad/px

    def info(self) -> dict[str, Any]:
        return {
            "psf_grid": [self.grid, self.grid],
            "psf_angle_per_pixel_rad": self.delta_theta_rad,
        }


def _required_grid(
    residual_axis_d: float,
    residual_perp_d: float,
    pupil_m: float,
    delta_theta: float,
) -> int:
    """Minimum FFT grid size that contains the whole blur without wrap-around."""

    radius_m = 0.5 * pupil_m
    geo_radius = max(abs(residual_axis_d), abs(residual_perp_d)) * radius_m
    support_radius = geo_radius * 1.06 + SUPPORT_MARGIN_AIRY * REF_WAVELENGTH / pupil_m
    needed = int(math.ceil(2.0 * support_radius / delta_theta))

    # Ensure enough pupil samples for the shortest wavelength.
    for wavelength, _ in WAVELENGTHS:
        needed = max(needed, int(math.ceil(MIN_PUPIL_SAMPLES * wavelength / (pupil_m * delta_theta))))
    return max(needed, MIN_PSF_GRID)


def _psf_grid_size(
    residual_axis_d: float,
    residual_perp_d: float,
    pupil_m: float,
    delta_theta: float,
) -> int:
    """Pick an FFT grid that contains the whole blur without wrap-around."""

    needed = _required_grid(residual_axis_d, residual_perp_d, pupil_m, delta_theta)
    if needed > 4096:  # hard safety cap; parameter ranges should never reach it
        needed = 4096
    return int(sp_fft.next_fast_len(needed, real=True))


def build_psf(
    residual_axis_d: float,
    residual_perp_d: float,
    axis_deg: float,
    pupil_mm: float,
    pixel_angle_rad: float,
) -> PsfResult:
    """Compute a polychromatic incoherent PSF on a common angular grid.

    The PSF sample spacing is ``<= min(lambda_min / pupil, pixel_angle / 2)``.
    For each wavelength the pupil is placed on a (possibly zero-padded) grid
    of ``N`` points; the physical grid width is ``lambda / delta_theta`` so the
    FFT always yields the same angular spacing ``delta_theta``.  Zero padding
    provides sub-pixel PSF sampling when the natural sampling is too coarse.
    """

    pupil_m = pupil_mm * 1e-3
    radius_m = 0.5 * pupil_m
    lambda_min = min(wl for wl, _ in WAVELENGTHS)

    delta_theta = min(lambda_min / pupil_m, pixel_angle_rad / 2.0)
    grid = _psf_grid_size(residual_axis_d, residual_perp_d, pupil_m, delta_theta)

    alpha = math.radians(axis_deg)
    cos_a, sin_a = math.cos(alpha), math.sin(alpha)
    center = grid // 2
    indices = np.arange(grid, dtype=np.float64) - center
    workers = -1 if grid >= 1024 else 1

    psf_total = np.zeros((grid, grid), dtype=np.float64)

    for wavelength, weight in WAVELENGTHS:
        # Sample spacing in physical pupil coordinates (metres).
        delta_x = wavelength / (grid * delta_theta)
        step = delta_x / radius_m  # spacing in units of pupil radius

        # Normalised pupil coordinates (unit = pupil radius), sampled only in
        # a thin band around the aperture.  Centre coordinates use ``center``
        # so the FFT-shifted PSF is centred at ``center``.
        coords = indices * step
        xx = coords[None, :]
        yy = coords[:, None]
        radii_sq = xx * xx + yy * yy
        sel = radii_sq <= (1.0 + step) ** 2
        rows, cols = np.nonzero(sel)
        x = coords[cols]
        y = coords[rows]
        r = np.sqrt(x * x + y * y)

        # Sub-pixel anti-aliased circular aperture.
        amplitude = np.clip((1.0 - r) / max(step, 1e-12) + 0.5, 0.0, 1.0)
        inside = amplitude > 0.0
        rows = rows[inside]
        cols = cols[inside]
        amplitude = amplitude[inside]
        x = x[inside]
        y = y[inside]

        # Rotate pupil coordinates into the principal meridians of the
        # cylinder: u along the axis (TABO, counter-clockwise from horizontal,
        # screen y axis points down), v perpendicular to it.
        u = x * cos_a - y * sin_a
        v = x * sin_a + y * cos_a
        opd = 0.5 * (radius_m * radius_m) * (residual_axis_d * u * u + residual_perp_d * v * v)
        phase = (2.0 * math.pi / wavelength) * opd

        pupil = np.zeros((grid, grid), dtype=np.complex64)
        pupil[rows, cols] = (amplitude * np.exp(1j * phase)).astype(np.complex64)

        field = sp_fft.fftshift(
            sp_fft.fft2(sp_fft.ifftshift(pupil), workers=workers),
            axes=(0, 1),
        )
        intensity = field.real.astype(np.float64) ** 2 + field.imag.astype(np.float64) ** 2
        psf_total += weight * intensity

    total = float(psf_total.sum())
    if not np.isfinite(total) or total <= 0.0:
        # Degenerate fallback: a delta function.
        psf_total = np.zeros((grid, grid), dtype=np.float64)
        psf_total[center, center] = 1.0
    else:
        psf_total /= total

    return PsfResult(psf=psf_total.astype(np.float32), grid=grid, delta_theta_rad=delta_theta)


def _symmetric_half_extent(psf: np.ndarray, tail: float = 2e-4) -> tuple[int, int]:
    """Half extents (x, y) that contain ``1 - 2*tail`` of the PSF energy."""

    grid = psf.shape[0]
    center = grid // 2

    def _one(marginal: np.ndarray) -> int:
        total = float(marginal.sum())
        if total <= 0.0:
            return 2
        cdf = np.cumsum(marginal) / total
        lo = int(np.searchsorted(cdf, tail, side="left"))
        hi = int(np.searchsorted(cdf, 1.0 - tail, side="right")) - 1
        hi = min(max(hi, 0), grid - 1)
        lo = min(max(lo, 0), grid - 1)
        return int(max(center - lo, hi - center, 3))

    # The largest symmetric odd crop around ``center``: for even grids the
    # centre column/row is at ``center`` and the right/bottom neighbour exists
    # only up to ``grid - 1``.
    cap_x = min(center, grid - 1 - center)
    cap_y = cap_x
    left_right = _one(psf.sum(axis=0))
    top_bottom = _one(psf.sum(axis=1))
    return min(left_right + 3, cap_x), min(top_bottom + 3, cap_y)


def psf_to_kernel(psf_result: PsfResult, pixel_angle_rad: float) -> tuple[np.ndarray, list[int]]:
    """Resample a fine PSF onto the photo's angular pixel grid.

    Returns ``(kernel, [height, width])``.  The kernel is non-negative, has
    odd dimensions and sums to one.  A 1x1 kernel means "no blur".
    """

    psf = psf_result.psf.astype(np.float64)
    total = float(psf.sum())
    if total <= 0.0:
        return np.ones((1, 1), dtype=np.float32), [1, 1]
    psf /= total

    grid = psf_result.grid
    center = grid // 2
    half_x, half_y = _symmetric_half_extent(psf)
    y0, y1 = center - half_y, center + half_y + 1
    x0, x1 = center - half_x, center + half_x + 1
    crop = psf[y0:y1, x0:x1]
    crop_sum = float(crop.sum())
    if crop_sum <= 0.0:
        return np.ones((1, 1), dtype=np.float32), [1, 1]
    crop = np.clip(crop / crop_sum, 0.0, None)

    scale = psf_result.delta_theta_rad / pixel_angle_rad

    def _kernel_dim(source: int) -> int:
        target = max(1, int(round(source * scale)))
        if target > 1 and target % 2 == 0:
            target -= 1
        return max(1, target)

    kx = _kernel_dim(crop.shape[1])
    ky = _kernel_dim(crop.shape[0])
    if kx == 1 and ky == 1:
        return np.ones((1, 1), dtype=np.float32), [1, 1]

    pil_crop = Image.fromarray(crop.astype(np.float32), mode="F")
    resized = pil_crop.resize((kx, ky), Image.Resampling.BOX)
    kernel = np.asarray(resized, dtype=np.float64)
    kernel = np.clip(kernel, 0.0, None)

    # Drop outer rows/columns that carry only negligible diffraction tails.
    # This keeps the convolution fast for sharp eyes while leaving defocus
    # and astigmatism kernels untouched.
    peak = float(kernel.max())
    if peak > 0.0:
        threshold = peak * 5e-4
        while kernel.shape[0] > 3 and max(float(kernel[0].max()), float(kernel[-1].max())) < threshold:
            kernel = kernel[1:-1, :]
        while kernel.shape[1] > 3 and max(float(kernel[:, 0].max()), float(kernel[:, -1].max())) < threshold:
            kernel = kernel[:, 1:-1]
    ky, kx = kernel.shape
    if kx <= 1 and ky <= 1:
        return np.ones((1, 1), dtype=np.float32), [1, 1]

    ksum = float(kernel.sum())
    if not np.isfinite(ksum) or ksum <= 0.0:
        return np.ones((1, 1), dtype=np.float32), [1, 1]
    kernel /= ksum
    return kernel.astype(np.float32), [ky, kx]


def _odd_kernel_size(extent_px: float, margin_px: int = 5) -> int:
    size = max(3, int(math.ceil(extent_px)) + margin_px)
    if size % 2 == 0:
        size += 1
    return size


def geometric_blur_kernel(
    residual_axis_d: float,
    residual_perp_d: float,
    axis_deg: float,
    pupil_mm: float,
    pixel_angle_rad: float,
) -> tuple[np.ndarray, list[int]]:
    """Analytic geometric-optics PSF for very large spherocylindrical blur.

    A defocused pupil maps onto a uniformly filled ellipse in angular space
    with semi-axes ``|E1| * a`` and ``|E2| * a`` (``a`` = pupil radius).  This
    is the ray-optics limit of ``build_psf`` and is used when the wave grid
    would exceed ``WAVE_PSF_MAX_GRID``.  Degenerate (line-focus) directions
    get a one-pixel-wide strip; edges are anti-aliased and lightly softened
    by diffraction.
    """

    pupil_m = pupil_mm * 1e-3
    radius_m = 0.5 * pupil_m
    r1 = abs(residual_axis_d) * radius_m  # semi-axis along cylinder axis
    r2 = abs(residual_perp_d) * radius_m  # semi-axis perpendicular to it

    alpha = math.radians(axis_deg)
    cos_a, sin_a = math.cos(alpha), math.sin(alpha)

    # Screen-space bounding box of the rotated ellipse.
    half_x = math.hypot(r1 * cos_a, r2 * sin_a)
    half_y = math.hypot(r1 * sin_a, r2 * cos_a)
    kx = _odd_kernel_size(2.0 * half_x / pixel_angle_rad)
    ky = _odd_kernel_size(2.0 * half_y / pixel_angle_rad)

    cx = (np.arange(kx, dtype=np.float64) - kx // 2) * pixel_angle_rad
    cy = (np.arange(ky, dtype=np.float64) - ky // 2) * pixel_angle_rad
    dx = cx[None, :]
    dy = cy[:, None]

    # Coordinates in the principal meridians (screen y points down; TABO axis
    # is measured counter-clockwise from +x as seen by the observer).
    p = dx * cos_a - dy * sin_a
    q = dx * sin_a + dy * cos_a

    # Give a degenerate line focus a strip roughly one output pixel wide.
    floor_radius = 0.55 * pixel_angle_rad
    a1 = max(r1, floor_radius)
    a2 = max(r2, floor_radius)
    rho = np.sqrt((p / a1) ** 2 + (q / a2) ** 2)

    # Anti-aliased edge: transition width is about half an output pixel.
    edge = min(0.6, 0.55 * pixel_angle_rad / min(a1, a2))
    kernel = 1.0 - smoothstep_np(1.0 - edge, 1.0 + edge, rho)
    kernel = np.clip(kernel, 0.0, None)

    # Tiny diffraction softening of the edge (sub-pixel in this regime).
    sigma_px = 0.4 * REF_WAVELENGTH / pupil_m / pixel_angle_rad
    if sigma_px > 0.06:
        kernel = ndimage.gaussian_filter(kernel, sigma=float(sigma_px), mode="constant")

    total = float(kernel.sum())
    if not np.isfinite(total) or total <= 0.0:
        return np.ones((1, 1), dtype=np.float32), [1, 1]
    kernel = (kernel / total).astype(np.float32)
    return kernel, [ky, kx]


def smoothstep_np(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def build_optical_kernel(
    state: OpticalState,
    params: SimulationParams,
    pixel_angle_rad: float,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Build the final PSF convolution kernel for one simulation request."""

    pupil_m = params.pupil_mm * 1e-3
    lambda_min = min(wl for wl, _ in WAVELENGTHS)
    delta_theta = min(lambda_min / pupil_m, pixel_angle_rad / 2.0)
    needed = _required_grid(
        state.residual_axis_d, state.residual_perp_d, pupil_m, delta_theta
    )

    if needed > WAVE_PSF_MAX_GRID:
        kernel, size = geometric_blur_kernel(
            state.residual_axis_d,
            state.residual_perp_d,
            params.axis_deg,
            params.pupil_mm,
            pixel_angle_rad,
        )
        info: dict[str, Any] = {
            "psf_model": "geometric",
            "psf_grid": size,
            "psf_angle_per_pixel_rad": pixel_angle_rad,
            "kernel_size_px": size,
            "pixel_angle_rad": pixel_angle_rad,
            "pupil_mm": params.pupil_mm,
        }
        return kernel, info

    psf_result = build_psf(
        residual_axis_d=state.residual_axis_d,
        residual_perp_d=state.residual_perp_d,
        axis_deg=params.axis_deg,
        pupil_mm=params.pupil_mm,
        pixel_angle_rad=pixel_angle_rad,
    )
    kernel, size = psf_to_kernel(psf_result, pixel_angle_rad)
    info = {
        "psf_model": "wave",
        **psf_result.info(),
        "kernel_size_px": size,
        "pixel_angle_rad": pixel_angle_rad,
        "pupil_mm": params.pupil_mm,
    }
    return kernel, info
