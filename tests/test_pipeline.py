from __future__ import annotations

import numpy as np
import pytest

from app.models import SimulationParams
from app.pipeline import (
    linear_to_srgb8,
    simulate_rgb,
    smoothstep,
    srgb_to_linear,
)


def gradient_energy(image: np.ndarray) -> tuple[float, float]:
    """Mean absolute neighbour differences along x and y."""

    data = image.astype(np.float32)
    dx = float(np.abs(np.diff(data, axis=1)).mean())
    dy = float(np.abs(np.diff(data, axis=0)).mean())
    return dx, dy


def rgb_luminance(image: np.ndarray) -> np.ndarray:
    data = image.astype(np.float32)
    return data[..., 0] * 0.2126 + data[..., 1] * 0.7152 + data[..., 2] * 0.0722


def pattern(height: int = 240, width: int = 320) -> np.ndarray:
    rng = np.random.default_rng(1234)
    return rng.integers(20, 235, size=(height, width, 3), dtype=np.uint8)


def test_colour_space_roundtrip():
    values = np.arange(256, dtype=np.uint8)
    triple = np.repeat(values[:, None, None], 3, axis=2)
    triple = np.repeat(triple, 4, axis=1)
    linear = srgb_to_linear(triple)
    restored = linear_to_srgb8(linear)
    assert np.array_equal(restored[..., 0], np.repeat(values[:, None], 4, axis=1))


def test_smoothstep_scalar_and_array_edges():
    assert smoothstep(0.0, 1.0, -1.0) == 0.0
    assert smoothstep(0.0, 1.0, 0.5) == pytest.approx(0.5)
    assert smoothstep(0.0, 1.0, 2.0) == 1.0
    result = smoothstep(np.array([1.0, 2.0]), np.array([2.0, 3.0]), np.array([1.5, 2.5]))
    assert result.tolist() == pytest.approx([0.5, 0.5])


def test_default_parameters_are_identity():
    source = pattern()
    output, meta = simulate_rgb(source, SimulationParams())
    assert np.array_equal(output, source)
    assert meta["optics"]["psf_model"] == "identity"
    assert meta["optics"]["kernel_size_px"] == [1, 1]
    assert meta["effects"]["applied"] == []


def test_myopia_blurs_and_stronger_power_blurs_more():
    source = pattern()
    low, _ = simulate_rgb(source, SimulationParams(sphere_d=-1.0))
    mid, _ = simulate_rgb(source, SimulationParams(sphere_d=-3.0))
    high, _ = simulate_rgb(source, SimulationParams(sphere_d=-6.0))

    dx0, dy0 = gradient_energy(source)
    dx1, dy1 = gradient_energy(low)
    dx3, dy3 = gradient_energy(mid)
    dx6, dy6 = gradient_energy(high)

    assert dx1 < dx0 and dy1 < dy0
    assert dx3 < dx1 and dy3 < dy1
    assert dx6 < dx3 and dy6 < dy3
    assert not np.array_equal(mid, source)


def test_astigmatism_smears_along_its_blur_direction_only():
    source = pattern()
    neutral_dx, neutral_dy = gradient_energy(source)

    # Pure cylinder C=-2, axis horizontal: PSF is elongated vertically.
    horizontal_axis, _ = simulate_rgb(source, SimulationParams(cylinder_d=-2.0, axis_deg=0.0))
    dx_a, dy_a = gradient_energy(horizontal_axis)
    assert dy_a / neutral_dy < dx_a / neutral_dx

    # Axis vertical: PSF is elongated horizontally, horizontal gradients suffer.
    vertical_axis, _ = simulate_rgb(source, SimulationParams(cylinder_d=-2.0, axis_deg=90.0))
    dx_b, dy_b = gradient_energy(vertical_axis)
    assert dx_b / neutral_dx < dy_b / neutral_dy

    assert not np.array_equal(horizontal_axis, vertical_axis)


def test_hyperopia_is_clear_when_young_but_not_at_age_60():
    source = pattern()
    young, meta_young = simulate_rgb(source, SimulationParams(sphere_d=3.0, age_years=30))
    older, meta_older = simulate_rgb(source, SimulationParams(sphere_d=3.0, age_years=60))
    assert np.array_equal(young, source)  # fully compensated by accommodation
    assert meta_young["effects"]["applied"] == []
    assert not np.array_equal(older, source)
    assert meta_older["optics"]["max_residual_power_d"] == pytest.approx(2.5)
    assert gradient_energy(older)[0] < gradient_energy(source)[0]


def test_glaucoma_darkens_periphery_and_preserves_centre():
    source = np.full((240, 320, 3), 128, dtype=np.uint8)
    output, meta = simulate_rgb(source, SimulationParams(glaucoma=70.0))
    assert "glaucoma" in meta["effects"]["applied"]
    # Centre of the preserved island is untouched.
    assert int(output[120, 160, 0]) == 128
    # Corners fall outside the preserved field: dark ghost instead of the scene.
    corner = float(output[0, 0].mean())
    assert corner < 70.0
    # Soft border: the mid-periphery lies between the two extremes.
    assert corner < float(output[0, 320 - 1].mean()) < 128.0 or corner < 128.0


def test_glaucoma_zero_is_identity():
    source = pattern()
    output, _ = simulate_rgb(source, SimulationParams(glaucoma=0.0))
    assert np.array_equal(output, source)


def test_amd_creates_central_scotoma_without_touching_corners():
    source = np.full((240, 320, 3), 128, dtype=np.uint8)
    output, meta = simulate_rgb(source, SimulationParams(amd=65.0))
    assert "amd" in meta["effects"]["applied"]
    assert float(output[120, 160].mean()) < 110.0  # centre is darkened / smeared
    assert np.array_equal(output[0, 0], source[0, 0])
    assert np.array_equal(output[-1, -1], source[-1, -1])


def test_amd_distorts_straight_lines_around_centre():
    image = np.zeros((240, 320, 3), dtype=np.uint8)
    image[:, 160] = 255  # straight vertical white line through the centre
    output, _ = simulate_rgb(image, SimulationParams(amd=80.0))
    # Away from the centre the line stays in the same column...
    assert output[20, 100].max() == 0 and output[20, 160].max() >= 245
    # ...but in the distorted zone its position shifts.
    shifted = [
        row
        for row in range(70, 170)
        if int(np.argmax(output[row, :, 0].astype(np.int16))) != 160
    ]
    assert len(shifted) > 5


def test_cataract_lowers_contrast_and_yellows_nuclear_type():
    # High-contrast checkerboard.
    yy, xx = np.mgrid[0:240, 0:320]
    checker = (((yy // 16) + (xx // 16)) % 2).astype(np.uint8)
    source = np.repeat((checker * 255)[..., None], 3, axis=2)

    blurred, meta = simulate_rgb(source, SimulationParams(cataract=80.0, cataract_type="nuclear"))
    assert "cataract" in meta["effects"]["applied"]
    assert float(rgb_luminance(blurred).std()) < float(rgb_luminance(source).std()) * 0.75

    grey = np.full((160, 200, 3), 180, dtype=np.uint8)
    for kind in ("nuclear", "cortical", "subcapsular"):
        tinted, _ = simulate_rgb(grey, SimulationParams(cataract=80.0, cataract_type=kind))
        pixel = tinted[80, 100].astype(int)
        assert pixel[2] < pixel[0]  # blue is absorbed more than red
    nuclear, _ = simulate_rgb(grey, SimulationParams(cataract=80.0, cataract_type="nuclear"))
    cortical, _ = simulate_rgb(grey, SimulationParams(cataract=80.0, cataract_type="cortical"))
    # Nuclear sclerosis has the strongest yellow-brown shift.
    assert (int(nuclear[80, 100, 0]) - int(nuclear[80, 100, 2])) > (
        int(cortical[80, 100, 0]) - int(cortical[80, 100, 2])
    )


def test_floaters_add_translucent_shadows_deterministically():
    source = np.full((300, 400, 3), 245, dtype=np.uint8)
    first, meta = simulate_rgb(source, SimulationParams(floaters=80.0))
    second, _ = simulate_rgb(source, SimulationParams(floaters=80.0))
    assert "floaters" in meta["effects"]["applied"]
    assert np.array_equal(first, second)
    darker = (first[..., 0].astype(int) < 225).sum()
    assert darker > 300
    assert float(first.min()) < 200.0
    # Shadows never brighten the background.
    assert int(first.max()) <= 245


def test_colour_deficiency_matrices_behave_as_expected():
    red = np.zeros((8, 8, 3), dtype=np.uint8)
    red[..., 0] = 255
    deutan, _ = simulate_rgb(red, SimulationParams(color_deficiency="deutan", color_deficiency_severity=1.0))
    protan, _ = simulate_rgb(red, SimulationParams(color_deficiency="protan", color_deficiency_severity=1.0))
    half, _ = simulate_rgb(red, SimulationParams(color_deficiency="deutan", color_deficiency_severity=0.5))
    zero, _ = simulate_rgb(red, SimulationParams(color_deficiency="deutan", color_deficiency_severity=0.0))

    assert np.array_equal(zero, red)
    # Pure red is no longer pure red and gains some green.
    assert 0 < int(deutan[0, 0, 0]) < 250
    assert int(deutan[0, 0, 1]) > 60
    # Protanopia darkens red perception more than deuteranopia.
    assert int(protan[0, 0, 1]) < int(deutan[0, 0, 1])
    assert int(protan[0, 0, 0]) < int(deutan[0, 0, 0])
    assert not np.array_equal(half, deutan)

    blue = np.zeros((8, 8, 3), dtype=np.uint8)
    blue[..., 2] = 255
    tritan, _ = simulate_rgb(blue, SimulationParams(color_deficiency="tritan", color_deficiency_severity=1.0))
    assert int(tritan[0, 0, 1]) > 20
    assert int(tritan[0, 0, 2]) < 250


def test_combined_pipeline_is_deterministic_and_reports_all_effects():
    source = pattern(180, 240)
    params = SimulationParams(
        sphere_d=-3.0,
        cylinder_d=-1.5,
        axis_deg=45.0,
        age_years=68,
        viewing_distance_m=0.5,
        pupil_mm=5.0,
        cataract=50.0,
        cataract_type="nuclear",
        floaters=40.0,
        glaucoma=30.0,
        amd=30.0,
        color_deficiency="deutan",
        color_deficiency_severity=0.8,
    )
    first, meta_one = simulate_rgb(source, params)
    second, meta_two = simulate_rgb(source, params)
    assert np.array_equal(first, second)
    assert first.shape == source.shape and first.dtype == np.uint8
    assert meta_one == meta_two
    assert meta_one["effects"]["applied"] == [
        "optics",
        "cataract",
        "floaters",
        "glaucoma",
        "amd",
        "color_deficiency",
    ]


def test_tiny_image_with_every_effect_does_not_fail():
    source = pattern(24, 32)
    params = SimulationParams(
        sphere_d=-6.0,
        cylinder_d=-3.0,
        axis_deg=45.0,
        pupil_mm=7.0,
        cataract=100.0,
        glaucoma=100.0,
        amd=100.0,
        floaters=100.0,
        color_deficiency="protan",
        color_deficiency_severity=1.0,
    )
    output, meta = simulate_rgb(source, params)
    assert output.shape == source.shape
    assert output.dtype == np.uint8
    assert len(meta["effects"]["applied"]) == 6


def test_presbyopia_depends_on_distance():
    source = pattern()
    far, _ = simulate_rgb(source, SimulationParams(age_years=60))
    near, _ = simulate_rgb(source, SimulationParams(age_years=60, viewing_distance_m=0.4))
    assert np.array_equal(far, source)  # 60-year-old emmetrope sees distance clearly
    assert not np.array_equal(near, source)
    assert gradient_energy(near)[0] < gradient_energy(source)[0]
