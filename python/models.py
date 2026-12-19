from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PlotConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)

    name: str = Field(default="Demo plot", min_length=1, max_length=80)
    area_m2: float = Field(default=1000, gt=0)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    soil_type: str = Field(default="Loam", min_length=1, max_length=80)
    field_capacity_pct: float = Field(default=30, gt=0, le=100)
    wilting_point_pct: float = Field(default=15, ge=0, lt=100)
    saturation_pct: float = Field(default=45, gt=0, le=100)
    crop: str = Field(default="Tomato", min_length=1, max_length=80)
    crop_stage: Literal["initial", "development", "mid-season", "late-season"] = "development"
    root_depth_m: float = Field(default=0.4, gt=0, le=5)
    irrigation_capacity_l_per_hour: float = Field(default=500, ge=0)
    water_available_l: float = Field(default=2000, ge=0)
    labour_hours: float = Field(default=4, ge=0)
    budget_inr: float = Field(default=1000, ge=0)
    risk_tolerance: Literal["low", "medium", "high"] = "medium"

    @model_validator(mode="after")
    def validate_relationships(self):
        if not self.wilting_point_pct < self.field_capacity_pct < self.saturation_pct:
            raise ValueError("Soil moisture must satisfy wilting point < field capacity < saturation")
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Latitude and longitude must be supplied together")
        return self


class WeatherLocation(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    latitude: float = Field(ge=6, le=38)
    longitude: float = Field(ge=68, le=98)


class SimulatorConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile: Literal["normal", "dry", "hot", "heavy-rain"] = "normal"
    seed: int = Field(default=42, ge=0, le=2147483647)
    enabled: bool = True


class SensorReading(BaseModel):
    sensor_id: str
    value: float
    unit: str
    quality: Literal["simulated", "valid", "suspect", "invalid"]
