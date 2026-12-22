"""Reference evapotranspiration methods and the offline local-weather estimate."""
import math
from datetime import timedelta, timezone

from twin_observations import ATMOSPHERE_IDS, observed, reading_map
from weather import parse_time


IST = timezone(timedelta(hours=5, minutes=30))
HOUR = timedelta(hours=1)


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


def hargreaves(mean, minimum, maximum, day, latitude):
    return max(0, 0.0023 * (mean + 17.8) * math.sqrt(max(0, maximum - minimum)) * extraterrestrial_radiation(day, latitude))


def daily_et0(temperatures, day, latitude):
    return hargreaves(sum(temperatures) / len(temperatures), min(temperatures), max(temperatures), day, latitude)


def daylight_weights(day, latitude, longitude):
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


def saturation_vapour_pressure(temperature):
    return 0.6108 * math.exp(17.27 * temperature / (temperature + 237.3))


def estimated_penman_monteith(mean, minimum, maximum, vapour_pressure, pressure_hpa, day, latitude):
    """FAO-56 daily PM with temperature-range radiation and assumed 2 m/s wind.

    Both missing inputs are estimates. Relative solar readings are never converted
    to absolute radiation without calibration.
    """
    pressure = pressure_hpa / 10  # hPa -> kPa
    gamma = 0.000665 * pressure
    es = (saturation_vapour_pressure(minimum) + saturation_vapour_pressure(maximum)) / 2
    ea = min(es, max(0, vapour_pressure))
    slope = 4098 * saturation_vapour_pressure(mean) / (mean + 237.3) ** 2
    ra = extraterrestrial_radiation(day, latitude) / 0.408
    # FAO-56 inland temperature-range radiation approximation.
    elevation = 293 / 0.0065 * (1 - (pressure / 101.3) ** (1 / 5.26))
    clear_sky = max(0, (0.75 + 2e-5 * elevation) * ra)
    solar = min(clear_sky, 0.16 * math.sqrt(max(0, maximum - minimum)) * ra)
    ratio = max(0.3, min(1, solar / clear_sky)) if clear_sky > 0 else 0.3
    longwave = 4.903e-9 * ((maximum + 273.16) ** 4 + (minimum + 273.16) ** 4) / 2
    longwave *= max(0, 0.34 - 0.14 * math.sqrt(ea)) * (1.35 * ratio - 0.35)
    net_radiation = 0.77 * solar - longwave
    wind = 2.0
    numerator = 0.408 * slope * net_radiation + gamma * 900 / (mean + 273) * wind * (es - ea)
    return max(0, numerator / (slope + gamma * (1 + 0.34 * wind)))


def hourly_observations(samples):
    """Aggregate the in-memory caller's sensor readings in local clock hours."""
    buckets = {}
    for sample in samples:
        start = parse_time(sample["observed_at"]).astimezone(IST).replace(minute=0, second=0, microsecond=0)
        readings = reading_map(sample)
        bucket = buckets.setdefault(start, {})
        for sensor in ATMOSPHERE_IDS:
            value = observed(readings, sensor)
            if value is not None:
                bucket.setdefault(sensor, []).append(value)
    return [{"start_at": time.isoformat(), "readings": {
        sensor: {"average": sum(values) / len(values), "minimum": min(values), "maximum": max(values), "count": len(values)}
        for sensor, values in bucket.items()}} for time, bucket in sorted(buckets.items())]


class LocalClimate:
    """A rolling sensor-based reference ET estimate plus an observed daylight profile."""
    def __init__(self, latitude, longitude, now, hourly):
        self.latitude = latitude
        self.longitude = longitude
        self.now = now
        cutoff = now - timedelta(hours=24)
        selected = [row for row in hourly if cutoff <= parse_time(row["start_at"]) + HOUR <= now + HOUR]
        self.rows = sorted(selected, key=lambda row: parse_time(row["start_at"]))
        temperatures = [row["readings"]["air_temperature"] for row in self.rows if "air_temperature" in row["readings"]]
        self.temperature_hours = len(temperatures)
        self.complete = self.temperature_hours >= 18
        self.mean = sum(row["average"] for row in temperatures) / len(temperatures) if temperatures else None
        self.minimum = min((row["minimum"] for row in temperatures), default=None)
        self.maximum = max((row["maximum"] for row in temperatures), default=None)
        self.assumed_range = bool(temperatures and not self.complete and self.maximum - self.minimum < 8)
        if self.assumed_range:
            self.minimum = min(self.minimum, self.mean - 4)
            self.maximum = max(self.maximum, self.mean + 4)
        vapours, pressures = [], []
        for row in self.rows:
            values = row["readings"]
            if "air_temperature" in values and "air_humidity" in values:
                vapours.append(saturation_vapour_pressure(values["air_temperature"]["average"]) * values["air_humidity"]["average"] / 100)
            if "air_pressure" in values:
                pressures.append(values["air_pressure"]["average"])
        self.vapour_pressure = sum(vapours) / len(vapours) if vapours else None
        self.pressure_hpa = sum(pressures) / len(pressures) if pressures else None
        self.use_pm = self.complete and len(vapours) >= 18 and len(pressures) >= 18
        self.solar = {}
        for row in self.rows:
            sensor = row["readings"].get("solar_intensity")
            if sensor:
                self.solar[parse_time(row["start_at"]).astimezone(IST).hour] = sensor["average"]
        self.uses_solar_profile = len(self.solar) >= 18 and max(self.solar.values(), default=0) > 0
        self.estimates = {}

    def reference(self, day):
        if day not in self.estimates:
            if self.mean is None:
                et0, hs, method = 4.0, None, "assumed-4mm-day"
            else:
                hs = hargreaves(self.mean, self.minimum, self.maximum, day, self.latitude)
                et0, method = hs, "local-hargreaves"
                if self.use_pm:
                    et0 = estimated_penman_monteith(self.mean, self.minimum, self.maximum, self.vapour_pressure,
                                                  self.pressure_hpa, day, self.latitude)
                    method = "local-estimated-penman-monteith"
            weights = daylight_weights(day, self.latitude, self.longitude)
            if self.uses_solar_profile:
                # Relative sensor light shapes the timing of ET, not the daily radiation total.
                peak = max(self.solar.values())
                geometry_peak = max(weights)
                adjusted = [self.solar.get(hour, weights[hour] / geometry_peak * peak) if weights[hour] > 0 else 0
                            for hour in range(24)]
                if sum(adjusted) > 0:
                    weights = [value / sum(adjusted) for value in adjusted]
            self.estimates[day] = et0, hs, method, weights
        return self.estimates[day]

    def hourly_et(self, timestamp):
        local = timestamp.astimezone(IST)
        daily, _, _, weights = self.reference(local.date())
        return daily * weights[local.hour]

    def temperature(self, timestamp):
        hour = timestamp.astimezone(IST).hour
        for row in reversed(self.rows):
            sensor = row["readings"].get("air_temperature")
            if sensor and parse_time(row["start_at"]).astimezone(IST).hour == hour:
                return sensor["average"]
        return self.mean if self.mean is not None else 27.0

    def metadata(self):
        daily, hs, method, _ = self.reference(self.now.astimezone(IST).date())
        assumptions = []
        if self.mean is None:
            assumptions.append("No usable air temperature history; illustrative ET0 of 4 mm/day and 27°C.")
        elif not self.complete:
            assumptions.append("Incomplete temperature history; daily ET and heat risks are provisional.")
        if self.assumed_range:
            assumptions.append("An illustrative 8°C daily temperature range was used where the measured range was smaller.")
        if self.use_pm:
            assumptions.append("Radiation estimated from the temperature range (inland coefficient 0.16); wind assumed 2 m/s.")
        if self.uses_solar_profile:
            assumptions.append("Observed relative sunlight shapes hourly ET distribution; daily ET is unchanged.")
        return {"method": method, "daily_et0_mm": round(daily, 3), "hargreaves_mm": None if hs is None else round(hs, 3),
                "temperature_hours": self.temperature_hours, "temperature_complete": self.complete,
                "temperature_mean_c": self.mean, "vapour_pressure_kpa": self.vapour_pressure,
                "pressure_hpa": self.pressure_hpa, "solar_profile": self.uses_solar_profile,
                "assumptions": assumptions, "confidence": "reduced" if self.complete else "low"}
