import math
import random

from models import PlotConfig, SensorReading, SimulatorConfig


SAMPLE_INTERVAL_SECONDS = 10


def simulate_readings(plot: PlotConfig, settings: SimulatorConfig, step: int) -> list[SensorReading]:
    """Reproducible demo observations; one step advances one sampling interval."""
    rng = random.Random(f"{settings.seed}:{settings.profile}:{step}")
    cycle = (1 + math.sin(step / 12)) / 2
    moisture = plot.field_capacity_pct - 2 + 2 * cycle
    temperature = 25 + 5 * cycle
    humidity = 65 - 12 * cycle
    pressure = 1012
    rain = 0.0

    if settings.profile == "dry":
        moisture = plot.wilting_point_pct + 3 - min(step * 0.15, 5)
        humidity = 32 + 5 * cycle
    elif settings.profile == "hot":
        moisture -= 6
        temperature += 12
        humidity -= 20
    elif settings.profile == "heavy-rain":
        moisture = plot.field_capacity_pct + (plot.saturation_pct - plot.field_capacity_pct) * cycle
        temperature -= 4
        humidity = 88 + 8 * cycle
        pressure = 1002
        # An interval accumulation, not a rainfall rate.
        rain = 0.1 + 0.3 * cycle

    def reading(sensor_id, value, unit, lower, upper):
        return SensorReading(sensor_id=sensor_id, value=round(max(lower, min(upper, value)), 2), unit=unit, quality="simulated")

    shallow = moisture + rng.uniform(-0.8, 0.8)
    deep = moisture + 2 + rng.uniform(-0.5, 0.5)
    return [
        reading("soil_moisture_shallow", shallow, "% VWC", 0, plot.saturation_pct),
        reading("soil_moisture_deep", deep, "% VWC", 0, plot.saturation_pct),
        reading("soil_temperature", temperature - 2 + rng.uniform(-0.4, 0.4), "°C", -10, 60),
        reading("air_temperature", temperature + rng.uniform(-0.5, 0.5), "°C", -20, 60),
        reading("air_humidity", humidity + rng.uniform(-2, 2), "% RH", 0, 100),
        reading("air_pressure", pressure + rng.uniform(-1, 1), "hPa", 850, 1100),
        reading("rainfall", rain, "mm", 0, 100),
    ]
