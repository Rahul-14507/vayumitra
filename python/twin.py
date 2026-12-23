"""Layer-aware tomato water balance, observation correction and demand forecasts."""
import math
from datetime import timedelta

from twin_et import IST, HOUR, LocalClimate, daily_et0, daylight_weights, extraterrestrial_radiation, hourly_observations, saturation_vapour_pressure
from twin_observations import SOIL_IDS, ATMOSPHERE_IDS, RainGauge, delivered_volume, elapsed_seconds, observed, reading_map, relevant_samples
from weather import location_key, parse_time, utc_now


KC = {"initial": 0.60, "development": 0.875, "mid-season": 1.15, "late-season": 0.975}
DEPLETION_FRACTION = 0.40
DRAINAGE_FRACTION = 0.08
HEAT_MODERATE_C = 32.0
HEAT_HIGH_C = 35.0
MODEL_VERSION = 2
DEMO_LOCATION = (18.9376, 74.3871)


def ceil_ist_hour(timestamp):
    local = timestamp.astimezone(IST)
    boundary = local.replace(minute=0, second=0, microsecond=0)
    return (boundary if local == boundary else boundary + HOUR).astimezone(timestamp.tzinfo)


def floor_ist_hour(timestamp):
    return timestamp.astimezone(IST).replace(minute=0, second=0, microsecond=0).astimezone(timestamp.tzinfo)


def align_forecast(rows, start, end, latitude, longitude):
    """Align hourly time grids, conserving preceding-hour rainfall and reference ET."""
    times = [parse_time(row["valid_at"]) for row in rows]
    temps = [float(row["temperature_c"]) for row in rows]
    if len(times) < 2 or any(right - left != HOUR for left, right in zip(times, times[1:])):
        raise ValueError("Forecast times must be consecutive hours")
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
        for index in range(len(times) - 1):
            if times[index] <= midpoint <= times[index + 1]:
                fraction = (midpoint - times[index]).total_seconds() / 3600
                temperature = temps[index] + fraction * (temps[index + 1] - temps[index])
                break
        else:
            raise ValueError("Forecast temperature does not cover the comparison interval")
        rain = 0.0
        et0 = 0.0
        covered = et_covered = 0.0
        for source_time, row in zip(times, rows):
            overlap = (min(stop, source_time) - max(cursor, source_time - HOUR)).total_seconds()
            if overlap > 0:
                rain += float(row["precipitation_mm"]) * overlap / 3600
                covered += overlap
                value = row.get("et0_mm")
                if isinstance(value, (int, float)) and math.isfinite(value) and value >= 0:
                    et0 += value * overlap / 3600
                    et_covered += overlap
        if covered < 3599.9:
            raise ValueError("Forecast rainfall does not cover the comparison interval")
        method = "provider-et0"
        if et_covered < 3599.9:
            local = cursor.astimezone(IST)
            day = local.date()
            if day not in daily:
                noon = local.replace(hour=12, minute=0, second=0, microsecond=0)
                nearest = sorted(range(len(times)), key=lambda i: abs((times[i] - noon).total_seconds()))[:24]
                daily[day] = (daily_et0([temps[i] for i in nearest], day, latitude), daylight_weights(day, latitude, longitude))
            daily_reference, weights = daily[day]
            et0 = daily_reference * weights[local.hour]
            method = "forecast-hargreaves"
        result.append({"start_at": cursor.isoformat(), "valid_at": stop.isoformat(), "temperature_c": temperature,
                       "rain_mm": rain, "et0_mm": et0, "et_method": method})
        cursor = stop
    return result


def soil_step(water, rain, irrigation, potential_et, field_capacity, wilting, saturation, *, hours=1):
    """One interval mass balance in mm; duration scales drainage."""
    incoming = water + rain + irrigation
    runoff = max(0.0, incoming - saturation)
    water = min(incoming, saturation)
    stress_limit = field_capacity - DEPLETION_FRACTION * (field_capacity - wilting)
    ks = max(0.0, min(1.0, (water - wilting) / (stress_limit - wilting)))
    actual_et = min(potential_et * ks, max(0.0, water - wilting))
    water -= actual_et
    drainage = max(0.0, water - field_capacity) * (1 - (1 - DRAINAGE_FRACTION) ** hours)
    return water - drainage, actual_et, drainage, runoff


class RootZone:
    """Two linked soil layers have identical soil properties and distinct storage."""
    def __init__(self, plot):
        fraction = plot.shallow_layer_fraction
        self.fractions = (fraction, 1 - fraction)
        self.depth = plot.root_depth_m * 1000
        self.depths = tuple(self.depth * part for part in self.fractions)
        self.fc = tuple(depth * plot.field_capacity_pct / 100 for depth in self.depths)
        self.wp = tuple(depth * plot.wilting_point_pct / 100 for depth in self.depths)
        self.sat = tuple(depth * plot.saturation_pct / 100 for depth in self.depths)
        self.threshold = sum(self.fc) - DEPLETION_FRACTION * (sum(self.fc) - sum(self.wp))

    def from_vwc(self, values):
        return tuple(min(limit, max(0, value * depth / 100)) for value, depth, limit in zip(values, self.depths, self.sat))

    def vwc(self, water):
        return tuple(value * 100 / depth for value, depth in zip(water, self.depths))

    def step(self, water, rain, irrigation, et, hours=1):
        shallow, shallow_et, percolation, excess = soil_step(water[0], rain, irrigation, et * self.fractions[0],
            self.fc[0], self.wp[0], self.sat[0], hours=hours)
        deep, deep_et, drainage, runoff = soil_step(water[1], percolation + excess, 0, et * self.fractions[1],
            self.fc[1], self.wp[1], self.sat[1], hours=hours)
        return (shallow, deep), shallow_et + deep_et, drainage, runoff


def risk_levels(water, temperature, field_capacity, wilting, saturation):
    threshold = field_capacity - DEPLETION_FRACTION * (field_capacity - wilting)
    depletion = max(0.0, min(1.0, (threshold - water) / (threshold - wilting)))
    excess = max(0.0, (water - field_capacity) / (saturation - field_capacity))
    return {"drought": "high" if depletion >= 0.5 else "moderate" if depletion > 0 else "low",
            "heat": "high" if temperature >= HEAT_HIGH_C else "moderate" if temperature >= HEAT_MODERATE_C else "low",
            "waterlogging": "high" if excess >= 0.8 else "moderate" if excess >= 0.5 else "low"}


def net_water_step(water, rain, potential_et, root):
    """Ideal net layer allowance to maintain readily available water.

    This independent budget assumes optimally available water and timely additions.
    It charges deficits once, preserves forecast rain ordering and uses potential
    rather than stress-reduced ET. Actual timing and pump losses are Stage 8.
    """
    shallow = min(root.sat[0], water[0] + rain)
    deep = min(root.sat[1], water[1] + max(0, water[0] + rain - root.sat[0]))
    shallow -= potential_et * root.fractions[0]
    percolation = max(0, shallow - root.fc[0]) * DRAINAGE_FRACTION
    shallow -= percolation
    deep = min(root.sat[1], deep + percolation) - potential_et * root.fractions[1]
    deep -= max(0, deep - root.fc[1]) * DRAINAGE_FRACTION
    values = (shallow, deep)
    thresholds = tuple(fc - DEPLETION_FRACTION * (fc - wp) for fc, wp in zip(root.fc, root.wp))
    needs = tuple(max(0, threshold - value) for threshold, value in zip(thresholds, values))
    return tuple(value + need for value, need in zip(values, needs)), sum(needs)


def simulate_water_balance(plot, initial_vwc, hours, *, rain_factor=1, et_factor=1, temperature_offset=0):
    root = RootZone(plot)
    water = root.from_vwc((initial_vwc, initial_vwc) if isinstance(initial_vwc, (int, float)) else initial_vwc)
    budget_water = water
    timeline = []
    for hour in hours:
        rain = hour["rain_mm"] * rain_factor
        et0 = hour["et0_mm"] * et_factor
        potential_et = et0 * KC[plot.crop_stage]
        temperature = hour["temperature_c"] + temperature_offset
        water, actual_et, drainage, runoff = root.step(water, rain, 0, potential_et)
        budget_water, required = net_water_step(budget_water, rain, potential_et, root)
        shallow, deep = root.vwc(water)
        layer_risks = [risk_levels(value, temperature, fc, wp, sat)
                       for value, fc, wp, sat in zip(water, root.fc, root.wp, root.sat)]
        risks = {key: max((risk[key] for risk in layer_risks), key=RISK_ORDER.get) for key in layer_risks[0]}
        timeline.append({"start_at": hour["start_at"], "valid_at": hour["valid_at"],
                         "soil_water_mm": sum(water), "shallow_water_mm": water[0], "deep_water_mm": water[1],
                         "soil_moisture_pct": sum(water) / root.depth * 100, "shallow_moisture_pct": shallow, "deep_moisture_pct": deep,
                         "root_deficit_mm": max(0, sum(root.fc) - sum(water)), "rain_mm": rain, "et0_mm": et0,
                         "et_method": hour.get("et_method"), "crop_water_need_mm": potential_et, "actual_et_mm": actual_et,
                         "net_irrigation_need_mm": required, "net_irrigation_need_l": required * plot.area_m2,
                         "drainage_mm": drainage, "runoff_mm": runoff, "temperature_c": temperature, "risks": risks})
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
              ("rain_mm", "et0_mm", "crop_water_need_mm", "actual_et_mm", "net_irrigation_need_mm", "drainage_mm", "runoff_mm")}
    first_day = sum(row["net_irrigation_need_mm"] for row in timeline[:24])
    return {**totals, "crop_water_need_l": round(totals["crop_water_need_mm"] * area_m2, 1),
            "net_irrigation_need_l": round(totals["net_irrigation_need_mm"] * area_m2, 1),
            "next_24h_irrigation_need_mm": round(first_day, 3),
            "next_24h_irrigation_need_l": round(first_day * area_m2, 1),
            "next_24h_coverage_hours": min(len(timeline), 24),
            "end_moisture_pct": round(timeline[-1]["soil_moisture_pct"], 2), "risks": risks}


def soil_values(plot, root, readings):
    values = []
    statuses = []
    expected_depths = (plot.shallow_probe_depth_m, plot.deep_probe_depth_m)
    for index, sensor in enumerate(SOIL_IDS):
        value = observed(readings, sensor)
        depth = readings.get(sensor, {}).get("depth_m") or expected_depths[index]
        lower = 0 if index == 0 else root.depths[0] / 1000
        upper = root.depths[0] / 1000 if index == 0 else root.depth / 1000
        # A probe outside its represented root layer cannot measure that layer's storage.
        if not lower < depth <= upper:
            status = "outside-root-layer"
        elif value is None:
            status = readings.get(sensor, {}).get("quality") or "missing"
            if status in ("simulated", "valid"):
                status = "invalid"
        elif value > plot.saturation_pct:
            status = "above-saturation"
        else:
            status = "usable"
        values.append(value if status == "usable" else None)
        statuses.append(status)
    return values, statuses


def assimilate(plot, samples, climate):
    """Replay each distinct measured interval, correcting with quality-checked probes."""
    root = RootZone(plot)
    anchor = None
    water = None
    previous = previous_readings = None
    gauge = RainGauge(plot)
    rain_total = irrigation_total = applied_total = correction = actual_et_total = drainage_total = runoff_total = 0.0
    uncertain_flow = missing_intervals = residual_flags = 0
    last_observed = [None, None]
    last_residual = [None, None]
    latest_observed = [None, None]
    latest_status = ["missing", "missing"]
    initialization = None
    anchor_storage = None
    for sample in samples:
        readings = reading_map(sample)
        values, latest_status = soil_values(plot, root, readings)
        latest_observed = values
        if water is None:
            if all(value is None for value in values):
                continue
            anchor = sample
            available = next(value for value in values if value is not None)
            water = root.from_vwc(tuple(value if value is not None else available for value in values))
            anchor_storage = sum(water)
            initialization = "both-probes" if all(value is not None for value in values) else "single-probe-estimate"
            for index, value in enumerate(values):
                if value is not None:
                    last_observed[index] = sample["observed_at"]
            gauge.consume(sample, readings, anchor)
        else:
            duration = elapsed_seconds(previous, sample)
            nominal = sample.get("interval_seconds") or duration
            if duration > 0:
                # Do not apply uncertain unobserved elapsed weather or invented irrigation in a long gap.
                if nominal and duration > 1.5 * nominal:
                    missing_intervals += 1
                model_seconds = min(duration, nominal) if nominal else duration
                rain = gauge.consume(sample, readings, anchor)
                delivered, applied, uncertain = delivered_volume(sample, readings, previous, previous_readings)
                uncertain_flow += int(uncertain)
                irrigation = applied / plot.area_m2
                et = climate.hourly_et(parse_time(sample["observed_at"])) * model_seconds / 3600 * KC[plot.crop_stage]
                water, actual_et, drainage, runoff = root.step(water, rain, irrigation, et, hours=model_seconds / 3600)
                rain_total += rain
                irrigation_total += delivered
                applied_total += applied
                actual_et_total += actual_et
                drainage_total += drainage
                runoff_total += runoff
                corrected = list(water)
                for index, value in enumerate(values):
                    if value is None:
                        continue
                    prediction = root.vwc(water)[index]
                    residual = value - prediction
                    last_residual[index] = round(residual, 2)
                    gain = 0.75
                    if abs(residual) > 8:
                        gain = 0.25
                        residual_flags += 1
                    delta = residual / 100 * root.depths[index] * gain
                    new_water = max(0, min(root.sat[index], water[index] + delta))
                    correction += new_water - water[index]
                    corrected[index] = new_water
                    last_observed[index] = sample["observed_at"]
                water = tuple(corrected)
        previous, previous_readings = sample, readings
    if water is None:
        return None
    confidence = "moderate" if all(value is not None for value in latest_observed) else "low"
    if initialization != "both-probes" or uncertain_flow or gauge.invalid or gauge.missing or missing_intervals or residual_flags:
        confidence = "low"
    wet = observed(reading_map(samples[-1]), "rain_detected")
    gauge_overdue = wet == 1 and (gauge.previous_sample is None or
        elapsed_seconds(gauge.previous_sample, samples[-1]) > 1.5 * plot.rain_sample_interval_seconds)
    if gauge_overdue:
        confidence = "low"
    shallow, deep = root.vwc(water)
    layers = [{"sensor_id": sensor, "depth_m": depth, "represented_thickness_m": thickness / 1000,
                "observed_moisture_pct": latest_observed[index], "estimated_moisture_pct": round(value, 2),
                "storage_mm": round(water[index], 3), "last_observed_at": last_observed[index],
                "residual_pct": last_residual[index], "input_quality": latest_status[index],
                "state": "corrected" if latest_observed[index] is not None else "model-estimated"}
              for index, (sensor, depth, thickness, value) in enumerate(zip(SOIL_IDS, (plot.shallow_probe_depth_m, plot.deep_probe_depth_m), root.depths, (shallow, deep)))]
    return {"vwc": (shallow, deep), "layers": layers, "root_water_mm": round(sum(water), 3),
            "root_deficit_mm": round(max(0, sum(root.fc) - sum(water)), 3),
            "readily_available_threshold_mm": round(root.threshold, 3),
            "deficit_to_threshold_mm": round(max(0, root.threshold - sum(water)), 3),
            "anchor_at": anchor["observed_at"], "anchor_storage_mm": round(anchor_storage, 3),
            "initialization": initialization, "confidence": confidence,
            "measured_rain_mm": round(rain_total, 3), "metered_irrigation_l": round(irrigation_total, 3),
            "estimated_applied_irrigation_l": round(applied_total, 3),
            "unverified_excess_irrigation_l": round(max(0, irrigation_total - applied_total), 3),
            "estimated_actual_et_mm": round(actual_et_total, 3), "drainage_mm": round(drainage_total, 3),
            "runoff_mm": round(runoff_total, 3), "observation_correction_mm": round(correction, 3),
            "mass_balance_residual_mm": round(sum(water) - (anchor_storage + rain_total + applied_total / plot.area_m2
                                              - actual_et_total - drainage_total - runoff_total + correction), 6),
            "rain_gauge_invalid": gauge.invalid, "rain_gauge_missing": gauge.missing,
            "last_rain_measurement_at": gauge.last_measurement_at, "rain_detected": wet, "rain_gauge_overdue": gauge_overdue,
            "uncertain_flow_intervals": uncertain_flow, "missing_intervals": missing_intervals,
            "large_residuals": residual_flags}


def offline_hours(climate, start, count=24):
    return [{"start_at": (hour := start + index * HOUR).isoformat(), "valid_at": (hour + HOUR).isoformat(),
             "temperature_c": climate.temperature(hour), "rain_mm": 0.0, "et0_mm": climate.hourly_et(hour),
             "et_method": climate.reference(hour.astimezone(IST).date())[2]} for index in range(count)]


def complete_run(entry, plot, vwc, aligned, scale, moisture_uncertainty):
    baseline = simulate_water_balance(plot, vwc, aligned)
    dry = simulate_water_balance(plot, tuple(max(0, v - moisture_uncertainty) for v in vwc), aligned,
                                 rain_factor=max(0, 1-0.5*scale), et_factor=1+0.2*scale, temperature_offset=2*scale)
    # Offline rain is unknown; do not model an invented rain event in the wet sensitivity case.
    wet = simulate_water_balance(plot, tuple(min(plot.saturation_pct, v + moisture_uncertainty) for v in vwc), aligned,
                                 rain_factor=1+0.5*scale, et_factor=max(0, 1-0.2*scale), temperature_offset=-2*scale)
    for row, dry_row, wet_row in zip(baseline, dry, wet):
        values = [item["soil_moisture_pct"] for item in (row, dry_row, wet_row)]
        row["moisture_range_pct"] = [round(min(values), 2), round(max(values), 2)]
        row["risk_range"] = {risk: [min((item["risks"][risk] for item in (row, dry_row, wet_row)), key=RISK_ORDER.get),
                                   max((item["risks"][risk] for item in (row, dry_row, wet_row)), key=RISK_ORDER.get)] for risk in row["risks"]}
        for key, value in row.items():
            if isinstance(value, float):
                row[key] = round(value, 4)
    summary = summarize(baseline, plot.area_m2)
    demand_cases = [sum(row["net_irrigation_need_mm"] for row in case[:24]) * plot.area_m2 for case in (dry, baseline, wet)]
    summary["next_24h_irrigation_range_l"] = [round(min(demand_cases), 1), round(max(demand_cases), 1)]
    entry.update({"status": "ready", "start_at": baseline[0]["start_at"], "end_at": baseline[-1]["valid_at"],
                  "sensitivity_scale": round(scale, 3), "hours": len(baseline), "summary": summary, "timeline": baseline,
                  "et_methods": sorted({hour["et_method"] for hour in aligned})})


def build_twin(plot, sample, weather_snapshot, now=None, *, history=None, hourly=None):
    now = now or utc_now()
    result = {"model_version": MODEL_VERSION, "generated_at": now.isoformat(), "crop": "Tomato", "crop_stage": plot.crop_stage,
              "crop_coefficient": KC[plot.crop_stage], "seasonal_water_need_mm": [400, 800],
              "providers": [], "status": "unavailable", "message": None}
    if plot.crop.strip().casefold() != "tomato":
        result["message"] = "The current model supports tomato. Select tomato in plot configuration."
        return result
    if not sample:
        result["message"] = "Waiting for the first soil moisture observation for this run."
        return result
    sample_age = max(0, (now - parse_time(sample["observed_at"])).total_seconds())
    if sample_age > 2 * 3600:
        result["message"] = "The latest soil observations are over two hours old. Resume sampling before estimating demand."
        return result
    samples = relevant_samples(sample, history)
    location = location_key(plot)
    latitude, longitude = location or DEMO_LOCATION
    climate = LocalClimate(latitude, longitude, now, hourly if hourly is not None else hourly_observations(samples))
    state = assimilate(plot, samples, climate)
    if state is None:
        result["message"] = "No quality-checked moisture observation in the current two-hour history."
        return result
    vwc = state.pop("vwc")
    if sample_age > 60:
        state["confidence"] = "low"
    root = RootZone(plot)
    atmosphere = {sensor: observed(reading_map(sample), sensor) for sensor in ATMOSPHERE_IDS}
    if atmosphere["air_temperature"] is not None and atmosphere["air_humidity"] is not None:
        atmosphere["vapour_pressure_deficit_kpa"] = round(saturation_vapour_pressure(atmosphere["air_temperature"]) *
                                                          (1 - atmosphere["air_humidity"] / 100), 3)
    else:
        atmosphere["vapour_pressure_deficit_kpa"] = None
    result.update({"initial_moisture_pct": round(sum(value * part for value, part in zip(vwc, root.fractions)), 2),
                   "initial_sample_id": sample["id"], "initial_sample_at": sample["observed_at"], "initial_source": sample["source"],
                   "sample_age_seconds": int(sample_age), "field_capacity_pct": plot.field_capacity_pct,
                   "wilting_point_pct": plot.wilting_point_pct, "saturation_pct": plot.saturation_pct,
                   "root_depth_m": plot.root_depth_m, "area_m2": plot.area_m2,
                   "location": {"latitude": latitude, "longitude": longitude}, "location_assumed": location is None,
                   "root_state": state, "local_et": climate.metadata(),
                   "atmosphere": atmosphere})
    weather_location = weather_snapshot.get("location")
    mock_offline = sample["source"] == "mock" and sample.get("connectivity") in ("offline", "sms-only")
    matching = weather_location and location == (weather_location["latitude"], weather_location["longitude"]) and not mock_offline
    moisture_uncertainty = 5 if state["confidence"] == "low" else 2
    eligible = []
    for provider in weather_snapshot["providers"] if matching else []:
        forecast = provider.get("forecast")
        rows = forecast.get("hours", []) if forecast else []
        entry = {"provider": provider["provider"], "weather_state": provider["state"], "fetched_at": provider["fetched_at"],
                 "age_seconds": provider.get("age_seconds"), "status": "unavailable"}
        result["providers"].append(entry)
        if not rows or provider["state"] not in ("fresh", "cached"):
            continue
        if entry["provider"] == "google" and (not entry["fetched_at"] or now - parse_time(entry["fetched_at"]) >= HOUR):
            entry["weather_state"] = "expired"
            entry["message"] = "Google forecast retention period elapsed."
            continue
        try:
            start = ceil_ist_hour(max(now, parse_time(rows[0]["valid_at"])))
            end = floor_ist_hour(parse_time(rows[-1]["valid_at"]))
        except (KeyError, TypeError, ValueError):
            entry["message"] = "Forecast times are invalid."
            continue
        if end - start >= HOUR and len(rows) >= 24 and all(row.get("precipitation_mm") is not None for row in rows):
            eligible.append((entry, rows, start, end))
        else:
            entry["message"] = "Insufficient future forecast coverage or missing rainfall amounts."
    if eligible:
        start = max(item[2] for item in eligible)
        end = min(item[3] for item in eligible)
        comparable = len(eligible) == 2 and end - start >= HOUR
        for entry, rows, own_start, own_end in eligible:
            run_start, run_end = (start, end) if comparable else (own_start, own_end)
            try:
                aligned = align_forecast(rows, run_start, run_end, latitude, longitude)
                scale = 1 + 0.1 * min((entry["age_seconds"] or 0) / 3600, 3) + (0.5 if state["confidence"] == "low" else 0)
                complete_run(entry, plot, vwc, aligned, scale, moisture_uncertainty)
                entry["confidence"] = "low" if state["confidence"] == "low" else "moderate" if entry["weather_state"] == "fresh" else "reduced"
            except (ValueError, TypeError, KeyError) as error:
                entry["message"] = str(error)
    ready = [entry for entry in result["providers"] if entry["status"] == "ready"]
    if not ready:
        local = {"provider": "local", "weather_state": "local-estimate", "fetched_at": None,
                 "age_seconds": None, "confidence": "low", "rain_assumption": "unknown; zero forecast rainfall assumed"}
        complete_run(local, plot, vwc, offline_hours(climate, ceil_ist_hour(now)), 2.0, moisture_uncertainty)
        result["providers"].append(local)
        ready = [local]
        result["message"] = ("Simulated offline mode. " if mock_offline else "No usable future weather forecast. ") + "Local ET with unknown future rainfall provides a provisional 24-hour irrigation estimate."
    result.update({"status": "ready", "comparable": len(ready) == 2 and ready[0]["start_at"] == ready[1]["start_at"] and ready[0]["end_at"] == ready[1]["end_at"]})
    return result
