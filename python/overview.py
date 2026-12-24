"""Read-only field dashboard estimates and their data sources."""

from datetime import timedelta

from irrigation import build_schedule
from models import IrrigationPolicy
from twin import build_twin
from weather import parse_time


def probe_estimates(plot, devices):
    estimates = {}
    for layer in ("shallow", "deep"):
        raw = devices.get(f"soil_{layer}", {}).get("ADC")
        if raw is None:
            estimates[layer] = None
            continue
        dry = getattr(plot, f"{layer}_raw_at_wilting")
        wet = getattr(plot, f"{layer}_raw_at_field_capacity")
        fraction = (raw - dry) / (wet - dry)
        vwc = plot.wilting_point_pct + fraction * (plot.field_capacity_pct - plot.wilting_point_pct)
        estimates[layer] = round(vwc, 2) if 0 <= vwc <= plot.saturation_pct else None
    return estimates


RAW_DRY_DEFAULT = 4095.0
DEEP_DRY_THRESHOLD_PCT = 35.0


def deep_moisture_pct(raw):
    if raw is None:
        return None
    return round(max(0.0, min(100.0, (1.0 - raw / RAW_DRY_DEFAULT) * 100.0)), 1)


def is_soil_dry(plot, hardware) -> bool:
    if hardware.get("state") != "live":
        return False
    devices = {device["id"]: {row["label"]: row["value"] for row in device["readings"]}
               for device in hardware.get("devices", [])}
    probes = probe_estimates(plot, devices)
    if plot.soil_calibration_confirmed and all(value is not None for value in probes.values()):
        soil_pct = round(probes["shallow"] * plot.shallow_layer_fraction +
                         probes["deep"] * (1 - plot.shallow_layer_fraction), 2)
        threshold = plot.wilting_point_pct + (plot.field_capacity_pct - plot.wilting_point_pct) * 0.35
        return soil_pct <= threshold
    deep_raw = devices.get("soil_deep", {}).get("ADC")
    if deep_raw is not None:
        if probes["deep"] is not None:
            threshold = plot.wilting_point_pct + (plot.field_capacity_pct - plot.wilting_point_pct) * 0.35
            return probes["deep"] <= threshold
        return deep_moisture_pct(deep_raw) <= DEEP_DRY_THRESHOLD_PCT
    raw = devices.get("soil_shallow", {}).get("ADC")
    if raw is None:
        return False
    if plot.shallow_raw_at_wilting > plot.shallow_raw_at_field_capacity:
        return raw >= plot.shallow_raw_at_wilting
    return raw <= plot.shallow_raw_at_wilting


def field_weather(weather, now, air, measured_at):
    providers = sorted(weather["providers"], key=lambda provider: (
        provider["state"] != "fresh", provider["provider"] != "open-meteo"))
    for provider in providers:
        if provider["state"] not in ("fresh", "cached"):
            continue
        rows = (provider.get("forecast") or {}).get("hours", [])
        current = next((row for row in reversed(rows)
                        if parse_time(row["valid_at"]) <= now < parse_time(row["valid_at"]) + timedelta(hours=1)), None)
        upcoming = next((row for row in rows if parse_time(row["valid_at"]) > now), None)
        if current or upcoming:
            # A local observation takes precedence within its matching hour. Keep the
            # original API values available and avoid applying a one-sample bias to future hours.
            paired = current and measured_at and parse_time(current["valid_at"]) <= measured_at
            return {"provider": provider["provider"], "state": provider["state"], "current": current,
                    "upcoming": upcoming, "paired": bool(paired), "local": air}
    return {"local": air, "location_set": weather["location"] is not None}


def overview_snapshot(storage, hardware, weather, now):
    plot = storage.get_plot()
    devices = {device["id"]: {row["label"]: row["value"] for row in device["readings"]}
               for device in hardware["devices"]} if hardware["state"] == "live" else {}
    dht = devices.get("dht11", {})
    solar = devices.get("solar", {}).get("ADC")
    solar_pct = (solar - plot.solar_raw_dark) / (plot.solar_raw_bright - plot.solar_raw_dark) * 100 if solar is not None else None
    air = {"temperature_c": dht.get("Temperature"), "humidity_pct": dht.get("Humidity"),
           "relative_sunlight_pct": solar_pct if solar_pct is not None and 0 <= solar_pct <= 100 else None}
    probes = probe_estimates(plot, devices)
    deep_raw = devices.get("soil_deep", {}).get("ADC")
    deep_pct = deep_moisture_pct(deep_raw)
    soil_pct = None
    if all(value is not None for value in probes.values()):
        soil_pct = round(probes["shallow"] * plot.shallow_layer_fraction +
                         probes["deep"] * (1 - plot.shallow_layer_fraction), 2)

    live_input = (plot.soil_calibration_confirmed and soil_pct is not None and
                  plot.shallow_probe_depth_m <= plot.root_depth_m * plot.shallow_layer_fraction <
                  plot.deep_probe_depth_m <= plot.root_depth_m)
    irrigation = storage.get_irrigation_status(now)
    measured_at = hardware["received_at"] if hardware["state"] == "live" else None
    if live_input:
        readings = [{"sensor_id": f"soil_moisture_{layer}", "value": value, "quality": "valid",
                     "depth_m": getattr(plot, f"{layer}_probe_depth_m")} for layer, value in probes.items()]
        readings += [{"sensor_id": sensor, "value": air[key], "quality": "valid"}
                     for sensor, key in (("air_temperature", "temperature_c"), ("air_humidity", "humidity_pct"))
                     if air[key] is not None]
        sample = {"id": hardware["sequence"], "observed_at": measured_at.isoformat(),
                  "source": "hardware", "readings": readings}
        twin = build_twin(plot, sample, weather, now)
        # This recommendation is advisory and is never persisted as a controller plan.
        plan = build_schedule(plot, twin, IrrigationPolicy.model_validate(irrigation["policy"]), {"used_l": 0}, now)
    else:
        plot, samples, hourly = storage.get_twin_inputs(now)
        twin = build_twin(plot, samples[0] if samples else None, weather, now, history=samples, hourly=hourly)
        plan = irrigation["plan"] if irrigation["plan_valid"] else None

    runs = [run for run in [irrigation["active_run"], *irrigation["recent_runs"]] if run]
    last_start = max((run["started_at"] for run in runs), key=parse_time, default=None)
    provider = next((run for name in ("open-meteo", "google", "local") for run in twin["providers"]
                     if run["provider"] == name and run["status"] == "ready"), None)
    forecast = None
    if provider:
        forecast = {key: provider[key] for key in ("provider", "weather_state", "confidence", "summary", "et_methods")}
        forecast["hours"] = [{key: row[key] for key in ("start_at", "valid_at", "net_irrigation_need_l",
                                                        "crop_water_need_mm", "et0_mm", "rain_mm")}
                             for row in provider["timeline"][:24]]

    pump_relay_on = devices.get("pump", {}).get("Relay D7") == "ON"
    soil_dry = is_soil_dry(plot, hardware)

    return {"observed_at": now.isoformat(), "hardware_state": hardware["state"], "hardware_at": measured_at,
            "pump": {"relay_on": pump_relay_on, "soil_dry": soil_dry},
            "plot": plot, "soil": {"layers": probes, "estimate_pct": soil_pct,
                                   "deep_raw": deep_raw, "deep_pct": deep_pct,
                                   "simulated_pct": twin.get("initial_moisture_pct") if not live_input else None,
                                   "simulated_age_seconds": twin.get("sample_age_seconds") if not live_input else None},
            "weather": field_weather(weather, now, air, measured_at), "forecast": forecast,
            "forecast_source": "field" if live_input else "simulator", "forecast_note": twin.get("message"),
            "crop_coefficient": twin["crop_coefficient"], "last_simulated_start": last_start,
            "recommendation": (plan or {}).get("recommended"), "plan_reason": (plan or {}).get("reason"),
            "water_history": storage.get_daily_flow_history()}
