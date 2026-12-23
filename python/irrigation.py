"""Feasible single-zone irrigation alternatives, evaluated on the twin's hourly water balance."""
import math
from datetime import timedelta

from twin import KC, DEPLETION_FRACTION, RootZone
from twin_et import IST
from weather import parse_time

SCHEDULER_VERSION = 1
PLAN_TTL_SECONDS = 90


def window_seconds(start, policy):
    """Seconds remaining in the permitted IST operating window; equal bounds mean all day."""
    if policy.window_start_minute == policy.window_end_minute:
        return 86400
    local = start.astimezone(IST)
    minute = local.hour * 60 + local.minute + local.second / 60 + local.microsecond / 60000000
    opening, closing = policy.window_start_minute, policy.window_end_minute
    if opening < closing:
        return max(0, (closing - minute) * 60) if opening <= minute < closing else 0
    if minute >= opening:
        return (1440 - minute + closing) * 60
    return (closing - minute) * 60 if minute < closing else 0


def allowed_run_seconds(start, policy):
    # A daily water budget is reconciled at midnight IST, so no approved run crosses it.
    local = start.astimezone(IST)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    return min(window_seconds(start, policy), (midnight - local).total_seconds())


def action_at(start, litres, plot, policy, end):
    rate = plot.irrigation_capacity_l_per_hour / 3600
    if rate <= 0 or litres <= 0:
        return None
    seconds = min(policy.max_runtime_seconds, int(allowed_run_seconds(start, policy)),
                  int((end - start).total_seconds()), int(litres / rate + 1e-9))
    if seconds < 1:
        return None
    # Use the same pulse granularity as the mock flow meter.
    pulses = math.floor(rate * seconds * plot.flow_pulses_per_litre)
    if pulses <= 0:
        return None
    volume = pulses / plot.flow_pulses_per_litre
    return {"start_at": start.isoformat(), "duration_seconds": seconds,
            "target_l": round(volume, 6), "target_mm": round(volume / plot.area_m2, 6)}


def evaluate(plot, initial, hours, actions, rain_factor=1, et_factor=1):
    root = RootZone(plot)
    water = root.from_vwc(initial)
    thresholds = [fc - DEPLETION_FRACTION * (fc - wp) for fc, wp in zip(root.fc, root.wp)]
    deficit_hours = wet_hours = unmet_et = drainage = runoff = 0.0
    stress_hours = 0
    timed = [(parse_time(item["start_at"]), parse_time(item["start_at"]) + timedelta(seconds=item["duration_seconds"]),
              item["target_l"] / plot.area_m2, item["duration_seconds"]) for item in actions]
    first = parse_time(hours[0]["start_at"])
    for index, hour in enumerate(hours):
        start, end = parse_time(hour["start_at"]), parse_time(hour["valid_at"])
        irrigation = 0.0
        for on, off, depth, duration in timed:
            # The twin state holds until the first forecast hour. Irrigation in the
            # preceding partial hour is applied at the beginning of this forecast.
            left = min(start, on) if index == 0 and on < first else start
            overlap = max(0, (min(end, off) - max(left, on)).total_seconds())
            irrigation += depth * overlap / duration
        et = hour["et0_mm"] * KC[plot.crop_stage] * et_factor
        water, actual_et, lost, excess = root.step(water, hour["rain_mm"] * rain_factor, irrigation, et)
        deficit = sum(max(0, limit - amount) for limit, amount in zip(thresholds, water))
        wet = sum(max(0, amount - fc) for amount, fc in zip(water, root.fc))
        deficit_hours += deficit
        wet_hours += wet
        stress_hours += int(deficit > 1e-6)
        unmet_et += et - actual_et
        drainage += lost
        runoff += excess
    return {"deficit_mm_hours": deficit_hours, "excess_mm_hours": wet_hours, "stress_hours": stress_hours,
            "unmet_et_mm": unmet_et, "drainage_mm": drainage, "runoff_mm": runoff,
            "end_deficit_mm": sum(max(0, limit - amount) for limit, amount in zip(thresholds, water))}


def score(metrics):
    # Quantities are normalized to millimetres or millimetre-hours. A 24-hour
    # equivalent penalty for unmet ET prioritizes crop protection over water use.
    return metrics["deficit_mm_hours"] + 24 * metrics["unmet_et_mm"] + metrics["excess_mm_hours"]


def candidate(plot, initial, hours, actions, strategy, sensitivity, moisture_uncertainty):
    baseline = evaluate(plot, initial, hours, actions)
    dry = evaluate(plot, [max(0, value - moisture_uncertainty) for value in initial], hours, actions,
                   max(0, 1 - 0.5 * sensitivity), 1 + 0.2 * sensitivity)
    wet = evaluate(plot, [min(plot.saturation_pct, value + moisture_uncertainty) for value in initial], hours, actions,
                   1 + 0.5 * sensitivity, max(0, 1 - 0.2 * sensitivity))
    # Conservative weighted evaluation across the same three weather cases.
    impact = (2 * score(baseline) + score(dry) + score(wet)) / 4
    total = sum(action["target_l"] for action in actions)
    # Modest explicit cost for net water supplied and drainage/runoff.
    cost = impact + 2 * total / plot.area_m2 + baseline["drainage_mm"] + baseline["runoff_mm"]
    return {"strategy": strategy, "actions": actions, "water_l": round(total, 6),
            "water_mm": round(total / plot.area_m2, 6), "score": round(cost, 6),
            "metrics": {key: round(value, 4) for key, value in baseline.items()},
            "stress_range_hours": [min(dry["stress_hours"], baseline["stress_hours"], wet["stress_hours"]),
                                   max(dry["stress_hours"], baseline["stress_hours"], wet["stress_hours"])]}


def build_schedule(plot, twin, policy, state, now):
    result = {"version": SCHEDULER_VERSION, "generated_at": now.isoformat(),
              "expires_at": (now + timedelta(seconds=PLAN_TTL_SECONDS)).isoformat(),
              "status": "unavailable", "reason": None, "alternatives": [], "recommended": None,
              "provider": None, "confidence": None,
              "available_water_l": round(max(0, plot.water_available_l - state["used_l"]), 6),
              "policy": policy.model_dump()}
    if twin.get("status") != "ready":
        result["reason"] = twin.get("message") or "Twin forecast unavailable."
        return result
    ready = {run["provider"]: run for run in twin["providers"] if run["status"] == "ready"}
    if not ready:
        result["reason"] = "No valid forecast to evaluate."
        return result
    provider = next((ready[name] for name in ("open-meteo", "google", "local") if name in ready), next(iter(ready.values())))
    hours = provider["timeline"][:24]
    initial = [layer["estimated_moisture_pct"] for layer in twin["root_state"]["layers"]]
    demand = provider["summary"]["next_24h_irrigation_need_l"]
    demand_range = provider["summary"].get("next_24h_irrigation_range_l", [demand, demand])
    upper_demand = max(demand, demand_range[1])
    sensitivity = provider["sensitivity_scale"]
    moisture_uncertainty = 5 if twin["root_state"]["confidence"] == "low" else 2
    result.update({"status": "ready", "provider": provider["provider"], "confidence": provider["confidence"],
                   "forecast_generated_at": twin["generated_at"], "sample_id": twin["initial_sample_id"],
                   "sample_at": twin["initial_sample_at"], "demand_l": demand,
                   "demand_range_l": demand_range, "model_version": twin["model_version"],
                   "sensitivity_scale": sensitivity, "moisture_uncertainty_pct": moisture_uncertainty,
                   "initial_moisture_pct": initial, "forecast_hours": [{key: h[key] for key in ("start_at", "valid_at", "rain_mm", "et0_mm", "temperature_c")} for h in hours],
                   "plot": plot.model_dump()})
    no_action = candidate(plot, initial, hours, [], "no-action", sensitivity, moisture_uncertainty)
    options = {"no-action": no_action}
    if not hours or upper_demand <= 0 or result["available_water_l"] <= 0 or plot.irrigation_capacity_l_per_hour <= 0:
        result["reason"] = ("The twin estimates sufficient water during the forecast window." if upper_demand <= 0 else
                            "Water allowance or pump capacity is unavailable.")
        result["recommended"] = no_action
        result["alternatives"] = [no_action]
        return result
    end = parse_time(hours[-1]["valid_at"])
    earliest = now
    if state.get("last_stop_at"):
        earliest = max(earliest, parse_time(state["last_stop_at"]) + timedelta(seconds=policy.min_rest_seconds))
    # Include due-now, the earliest permitted minute, opening boundaries and
    # forecast-hour starts. Absolute timestamps keep delayed choices stable.
    starts = {earliest}
    for hour in hours:
        start = parse_time(hour["start_at"])
        if start >= earliest:
            starts.add(start)
    for day in (now.astimezone(IST).date(), (now + timedelta(days=1)).astimezone(IST).date()):
        opening = now.astimezone(IST).replace(year=day.year, month=day.month, day=day.day, hour=0, minute=0, second=0, microsecond=0)
        opening += timedelta(minutes=policy.window_start_minute)
        if opening >= earliest:
            starts.add(opening)
    starts = sorted(start for start in starts if start < end and window_seconds(start, policy) >= 1)
    total = min(upper_demand, result["available_water_l"])
    amounts = sorted({total * fraction for fraction in (0.25, 0.5, 0.75, 1)} | {min(demand, total)})
    singles = []
    for start in starts:
        for amount in amounts:
            action = action_at(start, amount, plot, policy, end)
            if not action:
                continue
            strategy = "irrigate-now" if start <= now + timedelta(seconds=10) else "irrigate-later"
            option = candidate(plot, initial, hours, [action], strategy, sensitivity, moisture_uncertainty)
            singles.append(option)
            if strategy not in options or option["score"] < options[strategy]["score"]:
                options[strategy] = option
    # Evaluate split alternatives among the best candidate start times, including
    # the earliest permitted slot. Each action has its own runtime and rest limits.
    split_starts = sorted({parse_time(item["actions"][0]["start_at"]) for item in sorted(singles, key=lambda item: item["score"])[:8]} | set(starts[:2]))
    for first in split_starts:
        for second in starts:
            if second <= first:
                continue
            for amount in (total * 0.5, total):
                left = action_at(first, amount / 2, plot, policy, end)
                right = action_at(second, amount / 2, plot, policy, end)
                if not left or not right or first + timedelta(seconds=left["duration_seconds"] + policy.min_rest_seconds) > second:
                    continue
                if left["target_l"] + right["target_l"] > result["available_water_l"] + 1e-6:
                    continue
                option = candidate(plot, initial, hours, [left, right], "split-irrigation", sensitivity, moisture_uncertainty)
                if "split-irrigation" not in options or option["score"] < options["split-irrigation"]["score"]:
                    options["split-irrigation"] = option
    ranked = sorted(options.values(), key=lambda item: (item["score"], item["water_l"], item["actions"][0]["start_at"] if item["actions"] else ""))
    result["alternatives"] = ranked
    result["recommended"] = ranked[0]
    result["reason"] = ("No feasible watering window or runtime fits the current limits." if len(ranked) == 1 else
                        "Waiting has the lowest evaluated crop-stress and water-use cost." if ranked[0]["strategy"] == "no-action" else
                        "Selected the lowest combined crop-stress, excess-water and water-use cost across forecast sensitivity cases.")
    return result
