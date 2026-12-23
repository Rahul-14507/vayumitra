"""Quality-aware sensor history used by the root-zone twin."""
import math
from datetime import timedelta

from weather import parse_time


SOIL_IDS = ("soil_moisture_shallow", "soil_moisture_deep")
ATMOSPHERE_IDS = ("air_temperature", "air_humidity", "air_pressure", "solar_intensity")
RANGES = {
    "air_temperature": (-40, 65), "air_humidity": (0, 100),
    "air_pressure": (300, 1100), "solar_intensity": (0, 100),
    "soil_moisture_shallow": (0, 100), "soil_moisture_deep": (0, 100),
    "rain_detected": (0, 1), "pump_on": (0, 1),
    "rainfall_increment": (0, math.inf), "rain_gauge_distance": (0, math.inf),
    "flow_rate": (0, math.inf), "flow_expected": (0, math.inf),
    "flow_interval_volume": (0, math.inf), "flow_total_volume": (0, math.inf),
}
STATE_HISTORY_HOURS = 2


def reading_map(sample):
    return {row["sensor_id"]: row for row in sample["readings"]}


def observed(readings, sensor_id):
    row = readings.get(sensor_id)
    if not row or row.get("quality") not in ("valid", "simulated"):
        return None
    value = row.get("value")
    if not isinstance(value, (float, int)) or not math.isfinite(value):
        return None
    low, high = RANGES[sensor_id]
    return float(value) if low <= value <= high else None


def elapsed_seconds(previous, sample):
    """Mock samples carry elapsed simulated time independent of collection pauses."""
    if sample.get("source") == "mock" and sample.get("sequence") is not None and previous.get("sequence") is not None:
        interval = sample.get("interval_seconds")
        if interval:
            return max(0, sample["sequence"] - previous["sequence"]) * interval
    return max(0, (parse_time(sample["observed_at"]) - parse_time(previous["observed_at"])).total_seconds())


class RainGauge:
    """Assimilate measured depth once; invalid/reset readings never imply a rain amount."""
    def __init__(self, plot):
        self.plot = plot
        self.previous_distance = None
        self.previous_sample = None
        self.invalid = 0
        self.missing = 0
        self.last_measurement_at = None

    def consume(self, sample, readings, anchor):
        wet = observed(readings, "rain_detected")
        gauge = readings.get("rain_gauge_distance", {})
        increment = readings.get("rainfall_increment", {})
        actions = {event["details"].get("action") for event in sample.get("events", []) if event["event_type"] == "rain_gauge"}
        if actions.intersection({"reset", "start"}):
            self.previous_distance = self.previous_sample = None

        distance = observed(readings, "rain_gauge_distance")
        reported = observed(readings, "rainfall_increment")
        if gauge.get("quality") == "invalid" or increment.get("quality") == "invalid":
            self.invalid += 1
            self.previous_distance = self.previous_sample = None
            return 0.0
        if distance is None:
            if reported is not None and not gauge:
                # A calibrated upstream gauge may provide only its measured increment.
                interval = self.plot.rain_sample_interval_seconds
                self.last_measurement_at = sample["observed_at"]
                self.previous_sample = sample
                self.previous_distance = None
                return reported * min(1, elapsed_seconds(anchor, sample) / interval)
            if gauge.get("quality") == "missing" or increment.get("quality") == "missing" or (wet == 1 and not gauge):
                self.missing += 1
                self.previous_distance = self.previous_sample = None
            return 0.0
        if not self.plot.rain_min_distance_cm <= distance <= self.plot.rain_empty_distance_cm:
            self.invalid += 1
            self.previous_distance = self.previous_sample = None
            return 0.0

        previous_distance, previous_sample = self.previous_distance, self.previous_sample
        self.previous_distance, self.previous_sample = distance, sample
        self.last_measurement_at = sample["observed_at"]
        if actions.intersection({"reset", "start"}) or (previous_distance is not None and distance > previous_distance):
            # A new session or a drain/reset establishes a new baseline.
            return 0.0
        if previous_distance is None:
            if reported is None:
                return 0.0
            amount = reported
            interval = self.plot.rain_sample_interval_seconds
        else:
            amount = (previous_distance - distance) * 10 * self.plot.rain_storage_area_cm2 / self.plot.rain_catchment_area_cm2
            interval = elapsed_seconds(previous_sample, sample)
            if reported is not None and abs(amount - reported) > max(0.1, amount * 0.05):
                self.invalid += 1
                return 0.0
        # A measurement may include rain collected before the moisture anchor.
        available = elapsed_seconds(anchor, sample)
        return amount * min(1, available / interval) if interval > 0 else 0.0


def delivered_volume(sample, readings, previous, previous_readings):
    """Return metered pump-on litres, estimated applied litres and uncertainty."""
    flow = sample.get("flow")
    if flow:
        uncertain = flow["meter_quality"] != "valid" or flow["observed_condition"] not in ("normal", "insufficient-resolution")
        if not flow["pump_on"]:
            return 0.0, 0.0, uncertain
        return flow["metered_l"] or 0.0, flow["estimated_applied_l"] or 0.0, uncertain
    pump = observed(readings, "pump_on")
    if pump != 1:
        return 0.0, 0.0, pump is None or (observed(readings, "flow_rate") or 0) > 0
    volume = observed(readings, "flow_interval_volume")
    if volume is None:
        total = observed(readings, "flow_total_volume")
        before = observed(previous_readings, "flow_total_volume")
        previous_pump = observed(previous_readings, "pump_on")
        interval = sample.get("interval_seconds")
        contiguous = interval and elapsed_seconds(previous, sample) <= interval * 1.5
        if total is not None and before is not None and total >= before and previous_pump == 1 and contiguous:
            volume = total - before
        else:
            rate = observed(readings, "flow_rate")
            if rate is not None and contiguous:
                volume = rate * interval / 60
    if volume is None:
        return 0.0, 0.0, True
    # Historic pump-on flow is still counted. A high-flow surplus is uncertain.
    measured = observed(readings, "flow_rate")
    expected = observed(readings, "flow_expected")
    unusual = measured is not None and expected is not None and expected > 0 and abs(measured - expected) > expected * 0.25
    applied = volume
    if unusual and measured > expected and sample.get("interval_seconds"):
        applied = min(volume, expected * sample["interval_seconds"] / 60)
    return volume, applied, unusual


def relevant_samples(sample, history):
    """Never mix runs, sources, duplicates or samples after the forecast anchor."""
    if not sample:
        return []
    end = parse_time(sample["observed_at"])
    cutoff = end - timedelta(hours=STATE_HISTORY_HOURS)
    unique = {}
    for item in [*(history or []), sample]:
        if item.get("run_id") != sample.get("run_id") or item["source"] != sample["source"]:
            continue
        timestamp = parse_time(item["observed_at"])
        if cutoff <= timestamp <= end:
            unique[item["id"]] = item
    return sorted(unique.values(), key=lambda item: (parse_time(item["observed_at"]), item["id"]))
