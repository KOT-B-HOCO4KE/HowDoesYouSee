"""Curated presets returned by /api/v1/presets and used by the UI."""

from __future__ import annotations

from typing import Any

from .models import SimulationParams

# Each preset is a complete override on top of the default SimulationParams.
_PRESET_DEFINITIONS: list[dict[str, Any]] = [
    {
        "id": "normal",
        "title": "Норма",
        "note": "эмметропия",
        "category": "normal",
        "overrides": {},
    },
    {
        "id": "myopia",
        "title": "Близорукость",
        "note": "−3.00 D · вдаль",
        "category": "refraction",
        "overrides": {"sphere_d": -3.0},
    },
    {
        "id": "hyperopia",
        "title": "Дальнозоркость",
        "note": "+3.00 D · 60 лет",
        "category": "refraction",
        "overrides": {"sphere_d": 3.0, "age_years": 60},
    },
    {
        "id": "astigmatism",
        "title": "Астигматизм",
        "note": "−2.00 D · ось 180°",
        "category": "refraction",
        "overrides": {"cylinder_d": -2.0, "axis_deg": 180.0},
    },
    {
        "id": "presbyopia",
        "title": "Пресбиопия",
        "note": "60 лет · 40 см",
        "category": "refraction",
        "overrides": {"viewing_distance_m": 0.4, "age_years": 60},
    },
    {
        "id": "cataract",
        "title": "Катаракта",
        "note": "ядерная · 70 %",
        "category": "condition",
        "overrides": {"cataract": 70.0, "cataract_type": "nuclear", "age_years": 65},
    },
    {
        "id": "glaucoma",
        "title": "Глаукома",
        "note": "сужение поля · 70 %",
        "category": "condition",
        "overrides": {"glaucoma": 70.0, "age_years": 65},
    },
    {
        "id": "amd",
        "title": "Макулодистрофия",
        "note": "скотома · 65 %",
        "category": "condition",
        "overrides": {"amd": 65.0, "age_years": 72},
    },
    {
        "id": "floaters",
        "title": "Мушки в глазах",
        "note": "стекловидное тело",
        "category": "condition",
        "overrides": {"floaters": 70.0, "age_years": 35},
    },
    {
        "id": "color",
        "title": "Дальтонизм",
        "note": "дейтеранопия",
        "category": "color",
        "overrides": {
            "color_deficiency": "deutan",
            "color_deficiency_severity": 1.0,
        },
    },
]


def build_presets() -> list[dict[str, Any]]:
    """Return presets with fully resolved parameter sets."""

    result: list[dict[str, Any]] = []
    for item in _PRESET_DEFINITIONS:
        params = SimulationParams(**item["overrides"]).model_dump(mode="json")
        result.append(
            {
                "id": item["id"],
                "title": item["title"],
                "note": item["note"],
                "category": item["category"],
                "params": params,
            }
        )
    return result


PRESETS: list[dict[str, Any]] = build_presets()
