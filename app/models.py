"""Pydantic models: simulation parameters and JSON request bodies."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

CataractType = Literal["nuclear", "cortical", "subcapsular"]
ColorDeficiency = Literal["none", "protan", "deutan", "tritan"]
OutputFormat = Literal["auto", "jpeg", "png", "webp"]
ResponseFormat = Literal["image", "json"]


class SimulationParams(BaseModel):
    """Parameters of one vision simulation.

    Conventions
    -----------
    * ``sphere_d`` / ``cylinder_d`` follow a standard eyeglasses prescription in
      minus-cylinder form: negative sphere = myopia, positive = hyperopia;
      negative cylinder is the usual clinical notation. The cylinder power acts
      perpendicular to ``axis_deg``.
    * ``viewing_distance_m = null`` (or ``"inf"``) means the scene is far away.
    * Severity sliders are percentages 0..100.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    # --- Optical (wave-optics) part -------------------------------------
    sphere_d: float = Field(
        0.0,
        ge=-15.0,
        le=12.0,
        description="Сферическая рефракция по рецепту, D: <0 близорукость, >0 дальнозоркость.",
        json_schema_extra={"x-step": 0.25, "unit": "D"},
    )
    cylinder_d: float = Field(
        0.0,
        ge=-6.0,
        le=6.0,
        description="Цилиндр (астигматизм) по рецепту, D. Отрицательный — стандартная запись.",
        json_schema_extra={"x-step": 0.25, "unit": "D"},
    )
    axis_deg: float = Field(
        0.0,
        ge=0.0,
        le=180.0,
        description="Ось цилиндра в стандартной нотации TABO, °: 0/180 — горизонталь, 90 — вертикаль.",
        json_schema_extra={"x-step": 1, "unit": "deg"},
    )
    viewing_distance_m: float | None = Field(
        None,
        description="Расстояние до рассматриваемой сцены, м (0.1..20). null или 'inf' — вдаль.",
        json_schema_extra={"unit": "m"},
    )
    age_years: float = Field(
        30.0,
        ge=6.0,
        le=100.0,
        description="Возраст: задаёт запас аккомодации (18.5 − 0.3 × возраст, D).",
        json_schema_extra={"unit": "years"},
    )
    accommodation_amplitude_d: float | None = Field(
        None,
        ge=0.0,
        le=16.0,
        description="Ручной запас аккомодации, D. null — рассчитать по возрасту (формула Гофстеттера).",
        json_schema_extra={"unit": "D"},
    )
    pupil_mm: float = Field(
        4.0,
        ge=2.0,
        le=8.0,
        description="Диаметр зрачка, мм. Влияет на размер кружка рассеяния и дифракцию.",
        json_schema_extra={"x-step": 0.1, "unit": "mm"},
    )
    field_of_view_deg: float = Field(
        45.0,
        ge=20.0,
        le=100.0,
        description="Горизонтальное поле зрения, которое представляет фотография, °.",
        json_schema_extra={"unit": "deg"},
    )

    # --- Non-refractive impairments --------------------------------------
    cataract: float = Field(0.0, ge=0.0, le=100.0, description="Катаракта, 0..100 %.")
    cataract_type: CataractType = Field("nuclear", description="Тип катаракты.")
    glaucoma: float = Field(
        0.0, ge=0.0, le=100.0, description="Сужение поля зрения (модель поздней глаукомы), 0..100 %."
    )
    amd: float = Field(
        0.0, ge=0.0, le=100.0, description="Макулодистрофия: центральная скотома и искажение, 0..100 %."
    )
    floaters: float = Field(
        0.0, ge=0.0, le=100.0, description="Плавающие помутнения (мушки), 0..100 %."
    )
    color_deficiency: ColorDeficiency = Field(
        "none", description="Тип нарушения цветовосприятия (модель Машаду и соавт., 2009)."
    )
    color_deficiency_severity: float = Field(
        0.7, ge=0.0, le=1.0, description="Выраженность нарушения цветовосприятия, 0..1."
    )

    @field_validator("viewing_distance_m", mode="before")
    @classmethod
    def _parse_distance(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, str):
            text = value.strip().lower().replace(",", ".")
            if text in {"", "inf", "+inf", "infinity", "∞", "far", "вдаль"}:
                return None
            try:
                value = float(text)
            except ValueError as exc:
                raise ValueError("Ожидается число метров (0.1..20) или 'inf'") from exc
        if isinstance(value, (int, float)):
            if value != value:  # NaN
                raise ValueError("Расстояние не может быть NaN")
            if value <= 0 or value == float("inf"):
                return None
            if value > 20.0:
                raise ValueError("Расстояние должно быть не больше 20 м; для 'вдаль' используйте null или 'inf'")
            if value < 0.1:
                raise ValueError("Расстояние должно быть не меньше 0.1 м")
        return float(value) if value is not None else None

    @field_validator("cataract_type", "color_deficiency", mode="before")
    @classmethod
    def _lower_enum(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("sphere_d", "cylinder_d", "axis_deg", "age_years", "pupil_mm", "field_of_view_deg")
    @classmethod
    def _clean_zero(cls, value: float) -> float:
        return 0.0 if value == 0 else float(value)


class OutputOptions(BaseModel):
    """Encoding options for the JSON (base64) endpoint."""

    model_config = ConfigDict(extra="forbid")

    format: OutputFormat = Field("auto", description="Формат результата: auto, jpeg, png или webp.")
    quality: int = Field(88, ge=40, le=100, description="Качество JPEG/WebP, 40..100.")
    max_dimension: int | None = Field(
        None, ge=256, le=4096, description="Максимальная сторона результата, px. null — по умолчанию сервера."
    )


class Base64SimulationRequest(BaseModel):
    """JSON body for ``POST /api/v1/simulate/base64``."""

    model_config = ConfigDict(extra="forbid")

    image_base64: str = Field(
        ...,
        min_length=16,
        description="Изображение в base64; допускается data-URI (data:image/jpeg;base64,...).",
    )
    params: SimulationParams = Field(default_factory=SimulationParams)
    output: OutputOptions = Field(default_factory=OutputOptions)
