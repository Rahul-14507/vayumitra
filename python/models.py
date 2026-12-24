from typing import Literal
from datetime import datetime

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
    shallow_layer_fraction: float = Field(default=0.5, gt=0, lt=1)
    shallow_probe_depth_m: float = Field(default=0.1, gt=0, le=5)
    deep_probe_depth_m: float = Field(default=0.3, gt=0, le=5)
    shallow_raw_at_wilting: float = 800
    shallow_raw_at_field_capacity: float = 500
    deep_raw_at_wilting: float = 800
    deep_raw_at_field_capacity: float = 500
    soil_calibration_confirmed: bool = False
    solar_raw_dark: float = 0
    solar_raw_bright: float = 1000
    rain_catchment_area_cm2: float = Field(default=50, gt=0)
    rain_storage_area_cm2: float = Field(default=50, gt=0)
    rain_empty_distance_cm: float = Field(default=25, gt=0)
    rain_min_distance_cm: float = Field(default=3, ge=0)
    rain_sample_interval_seconds: int = Field(default=300, ge=300, le=600, multiple_of=10)
    flow_pulses_per_litre: float = Field(default=450, gt=0)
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
        if self.shallow_probe_depth_m >= self.deep_probe_depth_m:
            raise ValueError("Shallow probe must be above the deep probe")
        if (self.shallow_raw_at_wilting == self.shallow_raw_at_field_capacity
                or self.deep_raw_at_wilting == self.deep_raw_at_field_capacity):
            raise ValueError("Each moisture calibration must use two distinct raw values")
        if self.solar_raw_dark == self.solar_raw_bright:
            raise ValueError("Solar calibration must use distinct dark and bright values")
        if self.rain_min_distance_cm >= self.rain_empty_distance_cm:
            raise ValueError("Rain gauge minimum distance must be below the empty distance")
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
    flow_fault: Literal["none", "startup-transient", "low-flow", "no-flow", "moderate-high-flow", "high-flow", "unexpected-flow"] = "none"
    flow_meter_fault: Literal["none", "missing", "stuck", "noisy"] = "none"
    sensor_fault: Literal["none", "missing", "noisy", "drifting"] = "none"
    fault_sensor: Literal["soil_moisture_shallow", "soil_moisture_deep", "air_temperature", "air_humidity", "air_pressure", "solar_intensity"] = "soil_moisture_shallow"
    connectivity: Literal["wifi", "mobile-data", "sms-only", "offline"] = "wifi"


class IrrigationPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    profile: Literal["low-connectivity", "commercial"] = "low-connectivity"
    commercial_mode: Literal["manual", "automatic"] = "manual"
    window_start_minute: int = Field(default=0, ge=0, lt=1440)
    window_end_minute: int = Field(default=0, ge=0, lt=1440)
    max_runtime_seconds: int = Field(default=900, ge=10, le=7200)
    min_rest_seconds: int = Field(default=60, ge=10, le=3600)
    no_flow_timeout_seconds: int = Field(default=30, ge=10, le=300)

    @property
    def mode(self):
        return "automatic" if self.profile == "low-connectivity" else self.commercial_mode


class PolicyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy: IrrigationPolicy
    confirm_mode_change: bool = False


class PumpCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    command_id: str = Field(min_length=1, max_length=100)
    action: Literal["start", "stop", "emergency-stop", "reset-fault"]
    issued_at: datetime
    expires_at: datetime

    @model_validator(mode="after")
    def validate_times(self):
        if self.command_id.startswith("auto-"):
            raise ValueError("Command identifier is reserved for the scheduler")
        if self.issued_at.utcoffset() is None or self.expires_at.utcoffset() is None:
            raise ValueError("Command timestamps must include a timezone")
        return self


class SensorReading(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    sensor_id: str
    value: float | None
    unit: str
    quality: Literal["simulated", "valid", "suspect", "invalid", "missing", "not_sampled"]
    depth_m: float | None = Field(default=None, gt=0)
    raw_value: float | None = None
    raw_unit: str | None = None
    quality_reason: str | None = None

    @model_validator(mode="after")
    def validate_observation(self):
        if self.quality in ("valid", "simulated", "suspect") and self.value is None:
            raise ValueError("A usable observation must have a value")
        if self.quality in ("missing", "not_sampled") and self.value is not None:
            raise ValueError("Missing or unsampled observations cannot have a measured value")
        return self


class SampleEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    event_type: Literal["pump", "rain_gauge", "flow_condition", "connectivity", "sensor_fault", "alert"]
    details: dict
