"""Tomato root-zone water balance and forecast-based risk assessment."""

import math
from datetime import datetime, timedelta, timezone

from weather import location_key, parse_time, utc_now


IST = timezone(timedelta(hours=5, minutes=30))
HOUR = timedelta(hours=1)
KC = {"initial": 0.60, "development": 0.875, "mid-season": 1.15, "late-season": 0.975}
DEPLETION_FRACTION = 0.40
DRAINAGE_FRACTION = 0.08
HEAT_MODERATE_C = 32.0
HEAT_HIGH_C = 35.0


def ceil_ist_hour(timestamp):
    local = timestamp.astimezone(IST)
    boundary = local.replace(minute=0, second=0, microsecond=0)
    return (boundary if local == boundary else boundary + HOUR).astimezone(timezone.utc)


def floor_ist_hour(timestamp):
    return timestamp.astimezone(IST).replace(minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def extraterrestrial_radiation(day, latitude):
    """FAO-56 daily extraterrestrial radiation, converted from MJ/m² to mm."""
    j = day.timetuple().tm_yday
    phi = math.radians(latitude)
    dr = 1 + 0.033 * math.cos(2 * math.pi * j / 365)
    delta = 0.409 * math.sin(2 * math.pi * j / 365 - 1.39)
    sunset = math.acos(max(-1, min(1, -math.tan(phi) * math.tan(delta))))
    radiation = (24 * 60 / math.pi) * 0.082 * dr * (
        sunset * math.sin(phi) * math.sin(delta) + math.cos(phi) * math.cos(delta) * math.sin(sunset)
    )
    return max(0, radiation * 0.408)


def daily_et0(temperatures, day, latitude):
    """Hargreaves-Samani reference ET (FAO-56 equation 52), mm/day."""
    mean = sum(temperatures) / len(temperatures)
    difference = max(temperatures) - min(temperatures)
    return max(0, 0.0023 * (mean + 17.8) * math.sqrt(difference) * extraterrestrial_radiation(day, latitude))


def daylight_weights(day, latitude, longitude):
    """Distribute daily ET over daylight hours using solar elevation weights."""
    j = day.timetuple().tm_yday
    declination = 0.409 * math.sin(2 * math.pi * j / 365 - 1.39)
    phi = math.radians(latitude)
    angle = 2 * math.pi * (j - 81) / 364
    equation_minutes = 9.87 * math.sin(2 * angle) - 7.53 * math.cos(angle) - 1.5 * math.sin(angle)
    correction_hours = (4 * (longitude - 82.5) + equation_minutes) / 60
    weights = [max(0, math.sin(phi) * math.sin(declination) + math.cos(phi) * math.cos(declination) *
                   math.cos(math.pi * (hour + 0.5 + correction_hours - 12) / 12)) for hour in range(24)]
    total = sum(weights)
    return [weight / total for weight in weights] if total else [1 / 24] * 24


def align_forecast(rows, start, end, latitude, longitude):
    """Align hourly time grids, conserving reported preceding-hour rainfall."""
    times = [parse_time(row["valid_at"]) for row in rows]
    temps = [float(row["temperature_c"]) for row in rows]
    if any(row.get("precipitation_mm") is None for row in rows):
        raise ValueError("Forecast precipitation amounts are missing")
    if any(not math.isfinite(value) for value in temps):
        raise ValueError("Forecast temperatures are invalid")
    if any(not math.isfinite(float(row["precipitation_mm"])) or float(row["precipitation_mm"]) < 0 for row in rows):
        raise ValueError("Forecast precipitation amounts are invalid")
    daily = {}
    result = []
    cursor = start
    while cursor + HOUR <= end:
        stop = cursor + HOUR
        midpoint = cursor + HOUR / 2
        # Temperature interpolation at the midpoint; rain is an interval total.
        for index in range(len(times) - 1):
            if times[index] <= midpoint <= times[index + 1]:
                fraction = (midpoint - times[index]).total_seconds() / 3600
                temperature = temps[index] + fraction * (temps[index + 1] - temps[index])
                break
        else:
            raise ValueError("Forecast temperature does not cover the comparison interval")
        rain = 0.0
        covered = 0.0
        for source_time, row in zip(times, rows):
            overlap = (min(stop, source_time) - max(cursor, source_time - HOUR)).total_seconds()
            if overlap > 0:
                rain += float(row["precipitation_mm"]) * overlap / 3600
                covered += overlap
        if covered < 3599.9:
            raise ValueError("Forecast rainfall does not cover the comparison interval")
        local = cursor.astimezone(IST)
        day = local.date()
        if day not in daily:
            noon = local.replace(hour=12, minute=0, second=0, microsecond=0)
            # Use the nearest full 24-hour temperature window even at forecast edges.
            nearest = sorted(range(len(times)), key=lambda i: abs((times[i] - noon).total_seconds()))[:24]
            daily[day] = (daily_et0([temps[i] for i in nearest], day, latitude), daylight_weights(day, latitude, longitude))
        daily_reference, weights = daily[day]
        result.append({"start_at": cursor.isoformat(), "valid_at": stop.isoformat(),
                       "temperature_c": temperature, "rain_mm": rain,
                       "et0_mm": daily_reference * weights[local.hour]})
        cursor = stop
    return result


def soil_step(water, rain, irrigation, potential_et, field_capacity, wilting, saturation):
    """One hourly mass balance. All depths are millimetres of water."""
    incoming = water + rain + irrigation
    runoff = max(0.0, incoming - saturation)
    water = min(incoming, saturation)
    stress_limit = field_capacity - DEPLETION_FRACTION * (field_capacity - wilting)
    ks = max(0.0, min(1.0, (water - wilting) / (stress_limit - wilting)))
    actual_et = min(potential_et * ks, max(0.0, water - wilting))
    water -= actual_et
    drainage = max(0.0, water - field_capacity) * DRAINAGE_FRACTION
    water -= drainage
    return water, actual_et, drainage, runoff


def risk_levels(water, temperature, field_capacity, wilting, saturation):
    threshold = field_capacity - DEPLETION_FRACTION * (field_capacity - wilting)
    depletion = max(0.0, min(1.0, (threshold - water) / (threshold - wilting)))
    excess = max(0.0, (water - field_capacity) / (saturation - field_capacity))
    return {
        "drought": "high" if depletion >= 0.5 else "moderate" if depletion > 0 else "low",
        "heat": "high" if temperature >= HEAT_HIGH_C else "moderate" if temperature >= HEAT_MODERATE_C else "low",
        "waterlogging": "high" if excess >= 0.8 else "moderate" if excess >= 0.5 else "low",
    }


def simulate_water_balance(plot, initial_vwc, hours, *, rain_factor=1, et_factor=1, temperature_offset=0):
    depth_mm = plot.root_depth_m * 1000
    fc, wp, sat = (percent / 100 * depth_mm for percent in (plot.field_capacity_pct, plot.wilting_point_pct, plot.saturation_pct))
    water = min(sat, initial_vwc / 100 * depth_mm)
    timeline = []
    for hour in hours:
        rain = hour["rain_mm"] * rain_factor
        et0 = hour["et0_mm"] * et_factor
        potential_et = et0 * KC[plot.crop_stage]
        temperature = hour["temperature_c"] + temperature_offset
        water, actual_et, drainage, runoff = soil_step(water, rain, 0.0, potential_et, fc, wp, sat)
        timeline.append({"start_at": hour["start_at"], "valid_at": hour["valid_at"], "soil_water_mm": water,
                         "soil_moisture_pct": water / depth_mm * 100, "rain_mm": rain, "et0_mm": et0,
                         "crop_water_need_mm": potential_et, "actual_et_mm": actual_et,
                         "drainage_mm": drainage, "runoff_mm": runoff, "temperature_c": temperature,
                         "risks": risk_levels(water, temperature, fc, wp, sat)})
    return timeline


RISK_ORDER = {"low": 0, "moderate": 1, "high": 2}


def summarize(timeline, area_m2):
    risks = {}
    for risk in ("drought", "heat", "waterlogging"):
        peak = max((row["risks"][risk] for row in timeline), key=RISK_ORDER.get)
        risks[risk] = {"peak": peak, "risk_hours": sum(row["risks"][risk] != "low" for row in timeline),
                       "high_hours": sum(row["risks"][risk] == "high" for row in timeline),
                       "first_risk_at": next((row["start_at"] for row in timeline if row["risks"][risk] != "low"), None)}
        risks[risk]["sensitivity_peak"] = max((row["risk_range"][risk][1] for row in timeline), key=RISK_ORDER.get)
    totals = {name: round(sum(row[name] for row in timeline), 3) for name in
              ("rain_mm", "et0_mm", "crop_water_need_mm", "actual_et_mm", "drainage_mm", "runoff_mm")}
    return {**totals, "crop_water_need_l": round(totals["crop_water_need_mm"] * area_m2, 1),
            "end_moisture_pct": round(timeline[-1]["soil_moisture_pct"], 2), "risks": risks}


def build_twin(plot, sample, weather_snapshot, now=None):
    now = now or utc_now()
    result = {"generated_at": now.isoformat(), "crop": "Tomato", "crop_stage": plot.crop_stage,
              "crop_coefficient": KC[plot.crop_stage], "seasonal_water_need_mm": [400, 800],
              "providers": [], "status": "unavailable", "message": None}
    if plot.crop.strip().casefold() != "tomato":
        result["message"] = "The current model supports tomato. Select tomato in plot configuration."
        return result
    location = weather_snapshot.get("location")
    if not location or location_key(plot) != (location["latitude"], location["longitude"]):
        result["message"] = "Select a plot location and retrieve weather forecasts."
        return result
    if not sample:
        result["message"] = "Waiting for the first soil moisture observation."
        return result
    moisture = {row["sensor_id"]: row["value"] for row in sample["readings"] if row["quality"] in ("valid", "simulated")}
    if not {"soil_moisture_shallow", "soil_moisture_deep"}.issubset(moisture):
        result["message"] = "Two quality-checked soil moisture observations are required."
        return result
    initial_vwc = min(plot.saturation_pct, max(0, (moisture["soil_moisture_shallow"] + moisture["soil_moisture_deep"]) / 2))
    sample_age = max(0, (now - parse_time(sample["observed_at"])).total_seconds())
    result.update({"initial_moisture_pct": round(initial_vwc, 2), "initial_sample_id": sample["id"],
                   "initial_sample_at": sample["observed_at"], "initial_source": sample["source"], "sample_age_seconds": int(sample_age),
                   "field_capacity_pct": plot.field_capacity_pct, "wilting_point_pct": plot.wilting_point_pct,
                   "saturation_pct": plot.saturation_pct, "root_depth_m": plot.root_depth_m,
                   "area_m2": plot.area_m2, "location": location})
    eligible = []
    for provider in weather_snapshot["providers"]:
        forecast = provider.get("forecast")
        rows = forecast.get("hours", []) if forecast else []
        entry = {"provider": provider["provider"], "weather_state": provider["state"], "fetched_at": provider["fetched_at"], "age_seconds": provider.get("age_seconds"), "status": "unavailable"}
        result["providers"].append(entry)
        if not rows or provider["state"] not in ("fresh", "cached"):
            continue
        start = ceil_ist_hour(max(now, parse_time(rows[0]["valid_at"])))
        end = floor_ist_hour(parse_time(rows[-1]["valid_at"]))
        if end - start >= HOUR and len(rows) >= 24 and all(row.get("precipitation_mm") is not None for row in rows):
            eligible.append((entry, rows, start, end))
        else:
            entry["message"] = "Insufficient future forecast coverage or missing rainfall amounts."
    if not eligible:
        result["message"] = "No usable future weather forecast is available."
        return result
    start = max(item[2] for item in eligible)
    end = min(item[3] for item in eligible)
    comparable = len(eligible) == 2 and end - start >= HOUR
    result.update({"status": "ready", "comparable": comparable})
    for entry, rows, own_start, own_end in eligible:
        run_start, run_end = (start, end) if comparable else (own_start, own_end)
        try:
            aligned = align_forecast(rows, run_start, run_end, plot.latitude, plot.longitude)
            baseline = simulate_water_balance(plot, initial_vwc, aligned)
            scale = 1 + 0.1 * min((entry["age_seconds"] or 0) / 3600, 3)
            dry = simulate_water_balance(plot, initial_vwc, aligned, rain_factor=1-0.5*scale, et_factor=1+0.2*scale, temperature_offset=2*scale)
            wet = simulate_water_balance(plot, initial_vwc, aligned, rain_factor=1+0.5*scale, et_factor=1-0.2*scale, temperature_offset=-2*scale)
        except (ValueError, TypeError, KeyError) as error:
            entry["message"] = str(error)
            continue
        for row, dry_row, wet_row in zip(baseline, dry, wet):
            values = [row["soil_moisture_pct"], dry_row["soil_moisture_pct"], wet_row["soil_moisture_pct"]]
            row["moisture_range_pct"] = [round(min(values), 2), round(max(values), 2)]
            row["risk_range"] = {risk: [min((item["risks"][risk] for item in (row, dry_row, wet_row)), key=RISK_ORDER.get),
                                      max((item["risks"][risk] for item in (row, dry_row, wet_row)), key=RISK_ORDER.get)] for risk in row["risks"]}
            for key, value in row.items():
                if isinstance(value, float):
                    row[key] = round(value, 4)
        entry.update({"status": "ready", "start_at": run_start.isoformat(), "end_at": run_end.isoformat(), "sensitivity_scale": round(scale, 3),
                      "hours": len(baseline), "summary": summarize(baseline, plot.area_m2), "timeline": baseline})
    ready = [entry for entry in result["providers"] if entry["status"] == "ready"]
    result["comparable"] = comparable and len(ready) == 2
    if not ready:
        result.update({"status": "unavailable", "message": "No forecast could be transformed into a complete model run."})
    return result
