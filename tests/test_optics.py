from __future__ import annotations

import math

import numpy as np
import pytest

from app.models import SimulationParams
from app.optics import (
    accommodation_amplitude,
    build_optical_kernel,
    build_psf,
    compute_optical_state,
    geometric_blur_kernel,
    psf_to_kernel,
)

PIXEL_ANGLE = math.radians(45.0) / 1400.0


def moments_from_array(weights: np.ndarray, dx: np.ndarray, dy: np.ndarray) -> tuple[float, float, float]:
    w = weights.astype(np.float64)
    w = w / w.sum()
    x = dx[None, :]
    y = dy[:, None]
    return float((w * x * x).sum()), float((w * y * y).sum()), float((w * x * y).sum())


def psf_moments(residual_axis: float, residual_perp: float, axis: float, pupil: float = 4.0):
    result = build_psf(residual_axis, residual_perp, axis, pupil, PIXEL_ANGLE)
    coordinates = (np.arange(result.grid) - result.grid // 2) * result.delta_theta_rad
    return moments_from_array(result.psf, coordinates, coordinates), result


# ---------------------------------------------------------------------------
# Accommodation and residual vergence
# ---------------------------------------------------------------------------


def test_accommodation_amplitude_hofstetter():
    assert accommodation_amplitude(10) == pytest.approx(15.5)
    assert accommodation_amplitude(30) == pytest.approx(9.5)
    assert accommodation_amplitude(60) == pytest.approx(0.5)
    assert accommodation_amplitude(80) == 0.0
    assert accommodation_amplitude(6) == 16.0  # clipped


def test_emmetropia_is_optically_neutral():
    state = compute_optical_state(SimulationParams())
    assert state.is_optically_neutral
    assert state.max_residual_power_d == 0.0
    assert state.required_accommodation_d == pytest.approx(0.0)


def test_myopia_far_and_near():
    far = compute_optical_state(SimulationParams(sphere_d=-3.0))
    assert far.residual_axis_d == pytest.approx(3.0)
    assert far.residual_perp_d == pytest.approx(3.0)
    assert far.residual_spherical_equivalent_d == pytest.approx(3.0)
    assert far.required_accommodation_d == pytest.approx(-3.0)
    assert far.accommodation_used_d == 0.0
    assert not far.is_optically_neutral

    # A -3 D myope has a far point at 1/3 m: at that distance the target is sharp.
    near = compute_optical_state(SimulationParams(sphere_d=-3.0, viewing_distance_m=1.0 / 3.0))
    assert near.required_accommodation_d == pytest.approx(0.0, abs=1e-9)
    assert near.max_residual_power_d == pytest.approx(0.0, abs=1e-9)
    assert near.is_optically_neutral

    # At 1 m the same eye is still over-converged by 2 D.
    at_one_metre = compute_optical_state(SimulationParams(sphere_d=-3.0, viewing_distance_m=1.0))
    assert at_one_metre.residual_axis_d == pytest.approx(2.0)


def test_hyperopia_is_compensated_while_young_and_blurred_in_presbyopia():
    young = compute_optical_state(SimulationParams(sphere_d=3.0, age_years=30))
    assert young.accommodation_amplitude_d == pytest.approx(9.5)
    assert young.required_accommodation_d == pytest.approx(3.0)
    assert young.accommodation_used_d == pytest.approx(3.0)
    assert young.is_optically_neutral  # latent hyperopia: compensated by accommodation

    older = compute_optical_state(SimulationParams(sphere_d=3.0, age_years=60))
    assert older.accommodation_amplitude_d == pytest.approx(0.5)
    assert older.accommodation_used_d == pytest.approx(0.5)
    assert older.residual_axis_d == pytest.approx(-2.5)
    assert older.residual_spherical_equivalent_d == pytest.approx(-2.5)
    assert older.max_residual_power_d == pytest.approx(2.5)


def test_presbyopia_at_reading_distance():
    state = compute_optical_state(SimulationParams(viewing_distance_m=0.4, age_years=60))
    assert state.target_vergence_d == pytest.approx(2.5)
    assert state.required_accommodation_d == pytest.approx(2.5)
    assert state.accommodation_used_d == pytest.approx(0.5)
    assert state.residual_axis_d == pytest.approx(-2.0)
    assert state.residual_perp_d == pytest.approx(-2.0)


def test_manual_accommodation_override():
    state = compute_optical_state(
        SimulationParams(sphere_d=3.0, age_years=20, accommodation_amplitude_d=0.0)
    )
    assert state.accommodation_amplitude_d == 0.0
    assert state.accommodation_used_d == 0.0
    assert state.residual_axis_d == pytest.approx(-3.0)


def test_astigmatism_principal_meridians_and_invariants():
    # Sphere 0, cylinder -2 at axis 180 (classic with-the-rule notation, S=0).
    state = compute_optical_state(SimulationParams(cylinder_d=-2.0, axis_deg=180.0))
    assert state.required_accommodation_d == pytest.approx(-1.0)  # circle of least confusion
    assert state.residual_axis_d == pytest.approx(0.0)
    assert state.residual_perp_d == pytest.approx(2.0)
    assert state.residual_astigmatism_d == pytest.approx(-2.0)
    assert state.residual_spherical_equivalent_d == pytest.approx(1.0)
    assert state.max_residual_power_d == pytest.approx(2.0)

    # Compound myopic astigmatism: S=-3, C=-1.5 at far.
    compound = compute_optical_state(SimulationParams(sphere_d=-3.0, cylinder_d=-1.5))
    assert compound.residual_axis_d == pytest.approx(3.0)
    assert compound.residual_perp_d == pytest.approx(4.5)
    # Accommodation shifts both meridians equally: residual astigmatism == C.
    assert compound.residual_astigmatism_d == pytest.approx(-1.5)


@pytest.mark.parametrize(
    "raw,expected",
    [(None, None), ("inf", None), ("∞", None), ("", None), ("0.4", 0.4), (0.5, 0.5)],
)
def test_viewing_distance_parsing(raw, expected):
    params = SimulationParams(viewing_distance_m=raw)
    assert params.viewing_distance_m == expected


@pytest.mark.parametrize("bad", [0.05, 21.0, "abc", float("nan")])
def test_viewing_distance_rejects_invalid(bad):
    with pytest.raises(ValueError):
        SimulationParams(viewing_distance_m=bad)


def test_parameter_ranges_enforced():
    with pytest.raises(ValueError):
        SimulationParams(sphere_d=-15.25)
    with pytest.raises(ValueError):
        SimulationParams(pupil_mm=1.5)
    with pytest.raises(ValueError):
        SimulationParams(color_deficiency="achromat")
    with pytest.raises(ValueError):
        SimulationParams(unknown_field=1)


# ---------------------------------------------------------------------------
# Point-spread function
# ---------------------------------------------------------------------------


def test_psf_is_normalised_and_non_negative():
    for e1, e2, axis in [(3.0, 3.0, 0.0), (0.0, 2.0, 45.0), (-2.5, -0.5, 120.0), (0.0, 0.0, 0.0)]:
        result = build_psf(e1, e2, axis, 4.0, PIXEL_ANGLE)
        assert result.grid >= 160
        assert np.isfinite(result.psf).all()
        assert float(result.psf.min()) >= 0.0
        assert float(result.psf.sum()) == pytest.approx(1.0, rel=1e-5)


def test_psf_orientation_follows_cylinder_axis():
    # Pure cylinder C=-2: the blur is elongated perpendicular to the axis.
    # axis 0 (horizontal): elongated vertically.
    (vx, vy, cxy), _ = psf_moments(0.0, 2.0, 0.0)
    assert vy > 5.0 * vx
    assert abs(cxy) < 1e-10

    # axis 90 (vertical): elongated horizontally.
    (vx, vy, cxy), _ = psf_moments(0.0, 2.0, 90.0)
    assert vx > 5.0 * vy

    # axis 45: elongation along the 135-degree screen diagonal (down-right),
    # positive xy covariance in screen coordinates (y points down).
    (vx45, vy45, cxy45), _ = psf_moments(0.0, 2.0, 45.0)
    assert vx45 == pytest.approx(vy45, rel=0.05)
    assert cxy45 > 0.0

    # axis 135 mirrors the diagonal.
    (vx135, vy135, cxy135), _ = psf_moments(0.0, 2.0, 135.0)
    assert vx135 == pytest.approx(vy135, rel=0.05)
    assert cxy135 == pytest.approx(-cxy45, rel=0.05)


def test_psf_grows_with_defocus_and_pupil_size():
    (vx_low, vy_low, _), _ = psf_moments(1.0, 1.0, 0.0, pupil=4.0)
    (vx_high, vy_high, _), _ = psf_moments(4.0, 4.0, 0.0, pupil=4.0)
    assert vx_high > 5.0 * vx_low
    assert vy_high == pytest.approx(vx_high, rel=0.05)

    (vx_small, _, _), _ = psf_moments(3.0, 3.0, 0.0, pupil=3.0)
    (vx_large, _, _), _ = psf_moments(3.0, 3.0, 0.0, pupil=6.0)
    # Geometric blur variance scales with pupil diameter squared (~4x).
    assert vx_large / vx_small > 3.0


def test_kernel_resampling_properties():
    result = build_psf(3.0, 3.0, 0.0, 4.0, PIXEL_ANGLE)
    kernel, size = psf_to_kernel(result, PIXEL_ANGLE)
    assert size == list(kernel.shape)
    assert kernel.ndim == 2
    assert all(dim % 2 == 1 for dim in kernel.shape)
    assert kernel.dtype == np.float32
    assert float(kernel.min()) >= 0.0
    assert float(kernel.sum()) == pytest.approx(1.0, rel=1e-5)
    # 3 D with a 4 mm pupil: blur diameter ~ 3 * 0.004 rad / (45deg/1400) ~ 21 px.
    assert 17 <= kernel.shape[0] <= 45

    neutral = build_psf(0.0, 0.0, 0.0, 4.0, PIXEL_ANGLE)
    neutral_kernel, neutral_size = psf_to_kernel(neutral, PIXEL_ANGLE)
    assert neutral_size[0] <= 9 and neutral_size[1] <= 9
    assert float(neutral_kernel.sum()) == pytest.approx(1.0, rel=1e-5)

    # A coarser output grid (wider field of view / smaller image) => smaller kernel.
    coarse_kernel, coarse_size = psf_to_kernel(result, PIXEL_ANGLE * 2.0)
    assert coarse_size[0] < kernel.shape[0]
    assert float(coarse_kernel.sum()) == pytest.approx(1.0, rel=1e-5)


def test_geometric_fallback_matches_wave_psf_moments():
    e1, e2, axis, pupil = 6.0, 10.0, 30.0, 6.0
    wave = build_psf(e1, e2, axis, pupil, PIXEL_ANGLE)
    coords = (np.arange(wave.grid) - wave.grid // 2) * wave.delta_theta_rad
    wave_moments = moments_from_array(wave.psf, coords, coords)

    geo_kernel, size = geometric_blur_kernel(e1, e2, axis, pupil, PIXEL_ANGLE)
    gx = (np.arange(size[1]) - size[1] // 2) * PIXEL_ANGLE
    gy = (np.arange(size[0]) - size[0] // 2) * PIXEL_ANGLE
    geo_moments = moments_from_array(geo_kernel, gx, gy)

    assert float(geo_kernel.sum()) == pytest.approx(1.0, rel=1e-5)
    for wave_value, geo_value in zip(wave_moments, geo_moments):
        assert geo_value == pytest.approx(wave_value, rel=0.03)


def test_geometric_kernel_orientation():
    horizontal_axis, size_a = geometric_blur_kernel(0.0, 2.0, 0.0, 4.0, PIXEL_ANGLE)
    vertical_axis, size_b = geometric_blur_kernel(0.0, 2.0, 90.0, 4.0, PIXEL_ANGLE)
    assert size_a[0] > size_a[1]  # elongated vertically for axis 0
    assert size_b[1] > size_b[0]  # elongated horizontally for axis 90
    assert float(horizontal_axis.sum()) == pytest.approx(1.0, rel=1e-5)
    assert float(vertical_axis.sum()) == pytest.approx(1.0, rel=1e-5)


def test_extreme_blur_uses_fast_geometric_model():
    params = SimulationParams(
        sphere_d=-15.0,
        cylinder_d=-6.0,
        axis_deg=30.0,
        pupil_mm=8.0,
        field_of_view_deg=20.0,
    )
    state = compute_optical_state(params)
    pixel_angle = math.radians(params.field_of_view_deg) / 1400.0
    kernel, info = build_optical_kernel(state, params, pixel_angle)
    assert info["psf_model"] == "geometric"
    assert info["kernel_size_px"] == list(kernel.shape)
    assert all(dim % 2 == 1 for dim in kernel.shape)
    assert float(kernel.sum()) == pytest.approx(1.0, rel=1e-4)

    moderate = SimulationParams(sphere_d=-3.0)
    kernel_wave, info_wave = build_optical_kernel(
        compute_optical_state(moderate), moderate, PIXEL_ANGLE
    )
    assert info_wave["psf_model"] == "wave"
    assert kernel_wave.shape[0] >= 3
