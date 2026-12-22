import math
import random

from models import PlotConfig, SampleEvent, SensorReading, SimulatorConfig


SAMPLE_INTERVAL_SECONDS = 10
PUMP_CYCLE_STEPS = 60
PUMP_START_STEP = 3
PUMP_STOP_STEP = 15


def event(event_type, **details):
    return SampleEvent(event_type=event_type, details=details)


def flow_sample(plot, settings, step):
    """Return interval and run-total meter readings; no accumulated floating-point state."""
    completed_cycles, phase = divmod(step, PUMP_CYCLE_STEPS)
    pump_on = PUMP_START_STEP <= phase < PUMP_STOP_STEP and plot.irrigation_capacity_l_per_hour > 0
    nominal = plot.irrigation_capacity_l_per_hour / 60
    factors = {"none": 1, "low-flow": 0.35, "no-flow": 0, "high-flow": 1.6, "unexpected-flow": 1}
    running_pulses = round(nominal * factors[settings.flow_fault] * SAMPLE_INTERVAL_SECONDS / 60 * plot.flow_pulses_per_litre)
    idle_pulses = round(nominal * 0.25 * SAMPLE_INTERVAL_SECONDS / 60 * plot.flow_pulses_per_litre) if settings.flow_fault == "unexpected-flow" else 0
    on_steps = PUMP_STOP_STEP - PUMP_START_STEP
    running_steps = completed_cycles * on_steps + max(0, min(on_steps, phase - PUMP_START_STEP + 1))
    idle_steps = step + 1 - running_steps
    pulses = running_pulses if pump_on else idle_pulses
    total_pulses = running_steps * running_pulses + idle_steps * idle_pulses
    rate = pulses / plot.flow_pulses_per_litre * 60 / SAMPLE_INTERVAL_SECONDS
    expected = nominal if pump_on else 0
    condition = "normal"
    if nominal > 0:
        if pump_on and settings.flow_fault in ("low-flow", "no-flow", "high-flow"):
            condition = settings.flow_fault
        elif not pump_on and settings.flow_fault == "unexpected-flow":
            condition = "unexpected-flow"
    readings = [
        SensorReading(sensor_id="pump_on", value=int(pump_on), unit="boolean", quality="simulated"),
        SensorReading(sensor_id="pump_relay_on", value=int(pump_on), unit="boolean", quality="simulated"),
        SensorReading(sensor_id="flow_expected", value=round(expected, 6), unit="L/min", quality="simulated"),
        SensorReading(sensor_id="flow_rate", value=round(rate, 6), unit="L/min", quality="simulated", raw_value=pulses, raw_unit="pulses"),
        SensorReading(sensor_id="flow_interval_volume", value=round(pulses / plot.flow_pulses_per_litre, 6), unit="L", quality="simulated"),
        SensorReading(sensor_id="flow_total_volume", value=round(total_pulses / plot.flow_pulses_per_litre, 6), unit="L", quality="simulated", raw_value=total_pulses, raw_unit="pulses"),
    ]
    events = []
    if step == 0 or (nominal > 0 and phase in (PUMP_START_STEP, PUMP_STOP_STEP)):
        events.append(event("pump", state="on" if pump_on else "off", reason="mock_cycle"))
        events.append(event("flow_condition", label=condition, expected_l_min=round(expected, 6), measured_l_min=round(rate, 6)))
        if condition != "normal":
            events.append(event("alert", code="simulated_flow_fault", label=condition, delivery_status="simulated"))
    return readings, events


def rain_sample(plot, settings, step):
    """Generate a baseline, three rain increments and an empty-bottle reset per session."""
    interval_steps = plot.rain_sample_interval_seconds // SAMPLE_INTERVAL_SECONDS
    phase = step % (6 * interval_steps)
    wet_end = 3 * interval_steps
    active = settings.profile == "heavy-rain"
    wet = active and phase < wet_end
    measuring = active and phase <= wet_end and phase % interval_steps == 0
    readings = [
        SensorReading(sensor_id="rain_detected", value=int(wet), unit="boolean", quality="simulated"),
        SensorReading(sensor_id="rain_gauge_relay_on", value=int(measuring), unit="boolean", quality="simulated"),
    ]
    events = []
    distance = increment = None
    quality = "not_sampled"
    reason = "outside_gauge_sample"
    if measuring:
        session = step // (6 * interval_steps)
        if phase == 0:
            if session:
                events.append(event("rain_gauge", action="reset", session=session, reason="simulated_drain"))
            events.append(event("rain_gauge", action="start", session=session))
        catchment = plot.rain_catchment_area_cm2
        storage = plot.rain_storage_area_cm2
        # 36 mm/hour rain over the collection opening, in a cylindrical container.
        rainfall = 36 * phase * SAMPLE_INTERVAL_SECONDS / 3600
        distance = plot.rain_empty_distance_cm - rainfall / 10 * catchment / storage
        previous_rainfall = max(0, rainfall - 36 * plot.rain_sample_interval_seconds / 3600)
        previous_distance = plot.rain_empty_distance_cm - previous_rainfall / 10 * catchment / storage
        quality, reason = "simulated", None
        if distance < plot.rain_min_distance_cm or previous_distance < plot.rain_min_distance_cm:
            distance = max(0, distance)
            quality, reason = "invalid", "gauge_overflow_or_blind_zone"
        else:
            increment = (previous_distance - distance) * 10 * storage / catchment
        events.append(event("rain_gauge", action="measurement", session=session, quality=quality,
                            distance_cm=round(distance, 6), increment_mm=None if increment is None else round(increment, 6),
                            relay_powered_for_sample=True, relay_off_after_sample=True))
        if phase == wet_end:
            events.append(event("rain_gauge", action="end", session=session))
    readings.extend([
        SensorReading(sensor_id="rain_gauge_distance", value=None if distance is None else round(distance, 6),
                      unit="cm", quality=quality, quality_reason=reason),
        SensorReading(sensor_id="rainfall_increment", value=None if increment is None else round(increment, 6),
                      unit="mm", quality=quality, quality_reason=reason),
    ])
    return readings, events


def simulate_sample(plot: PlotConfig, settings: SimulatorConfig, step: int) -> tuple[list[SensorReading], list[SampleEvent]]:
    """Reproduce a mock observation interval from its configuration, seed and sequence."""
    rng = random.Random(f"{settings.seed}:{settings.profile}:{step}")
    fault_rng = random.Random(f"{settings.seed}:{settings.fault_sensor}:{step}:fault")
    hour = (8 + step * SAMPLE_INTERVAL_SECONDS / 3600) % 24
    sunlight = max(0, math.sin(math.pi * (hour - 6) / 12)) if 6 <= hour <= 18 else 0
    temperature_cycle = math.cos((hour - 15) * math.pi / 12)
    temperature = 27 + 6 * temperature_cycle
    humidity = 65 - 12 * temperature_cycle
    pressure = 1012
    cycle = (1 + math.sin(step / 12)) / 2
    moisture = plot.field_capacity_pct - 2 + 2 * cycle
    shallow, deep = moisture - 1, moisture + 2

    if settings.profile == "dry":
        shallow = plot.wilting_point_pct + 3 - min(step * 0.04, 5)
        deep = plot.wilting_point_pct + 9 - min(step * 0.015, 4)
        humidity = 32 + 5 * cycle
    elif settings.profile == "hot":
        shallow -= 6
        deep -= 3
        temperature += 12
        humidity -= 20
    elif settings.profile == "heavy-rain":
        rain_phase = step % (6 * plot.rain_sample_interval_seconds // SAMPLE_INTERVAL_SECONDS)
        wetness = min(1, rain_phase / (3 * plot.rain_sample_interval_seconds / SAMPLE_INTERVAL_SECONDS))
        shallow = plot.field_capacity_pct + (plot.saturation_pct - plot.field_capacity_pct) * wetness
        deep = plot.field_capacity_pct + (plot.saturation_pct - plot.field_capacity_pct) * wetness ** 2 * 0.7
        temperature -= 4
        humidity = 88 + 8 * cycle
        pressure = 1002
        sunlight *= 0.3

    flow_readings, flow_events = flow_sample(plot, settings, step)
    rain_readings, rain_events = rain_sample(plot, settings, step)
    delivered = next(reading.value for reading in flow_readings if reading.sensor_id == "flow_interval_volume")
    # Illustrative wetting response; the physical water balance is revised in Stage 7.
    shallow += min(2, delivered / plot.area_m2 / (plot.root_depth_m * plot.shallow_layer_fraction * 10))

    def reading(sensor_id, value, unit, lower, upper, depth=None, calibration=None):
        quality = "simulated"
        reason = None
        if sensor_id == settings.fault_sensor and settings.sensor_fault != "none":
            reason = settings.sensor_fault
            if reason == "missing":
                return SensorReading(sensor_id=sensor_id, value=None, unit=unit, quality="missing",
                                     depth_m=depth, quality_reason=reason)
            width = upper - lower
            value += (fault_rng.choice((-1, 1)) * fault_rng.uniform(0.08, 0.2) * width
                      if reason == "noisy" else min(0.2, (step + 1) * 0.001) * width)
            quality = "suspect"
        value = round(max(lower, min(upper, value)), 2)
        raw = None
        if calibration is not None:
            value_a, raw_a, value_b, raw_b = calibration
            raw = round(raw_a + (value - value_a) * (raw_b - raw_a) / (value_b - value_a), 3)
        return SensorReading(sensor_id=sensor_id, value=value, unit=unit, quality=quality, depth_m=depth,
                             raw_value=raw, raw_unit="mock_raw" if raw is not None else None, quality_reason=reason)

    readings = [
        reading("soil_moisture_shallow", shallow + rng.uniform(-0.8, 0.8), "% VWC", 0, plot.saturation_pct,
                plot.shallow_probe_depth_m, (plot.wilting_point_pct, plot.shallow_raw_at_wilting,
                                            plot.field_capacity_pct, plot.shallow_raw_at_field_capacity)),
        reading("soil_moisture_deep", deep + rng.uniform(-0.5, 0.5), "% VWC", 0, plot.saturation_pct,
                plot.deep_probe_depth_m, (plot.wilting_point_pct, plot.deep_raw_at_wilting,
                                         plot.field_capacity_pct, plot.deep_raw_at_field_capacity)),
        reading("air_temperature", temperature + rng.uniform(-0.5, 0.5), "°C", -20, 60),
        reading("air_humidity", humidity + rng.uniform(-2, 2), "% RH", 0, 100),
        reading("air_pressure", pressure + rng.uniform(-1, 1), "hPa", 850, 1100),
        reading("solar_intensity", sunlight * 100, "% relative", 0, 100,
                calibration=(0, plot.solar_raw_dark, 100, plot.solar_raw_bright)),
        *rain_readings,
        *flow_readings,
    ]
    events = [*rain_events, *flow_events]
    if step == 0:
        events.append(event("connectivity", mode=settings.connectivity,
                            weather_transport=settings.connectivity in ("wifi", "mobile-data"),
                            cellular=settings.connectivity in ("mobile-data", "sms-only")))
        if settings.sensor_fault != "none":
            events.append(event("sensor_fault", sensor_id=settings.fault_sensor, label=settings.sensor_fault))
    return readings, events


def simulate_readings(plot: PlotConfig, settings: SimulatorConfig, step: int) -> list[SensorReading]:
    return simulate_sample(plot, settings, step)[0]
