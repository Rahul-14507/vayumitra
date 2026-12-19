"""Independent hourly weather forecasts, normalized to metric units and UTC."""

import json
import math
import os
import threading
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


FORECAST_HOURS = 72
REFRESH_MINUTES = 30
RETRY_MINUTES = 5
PROVIDERS = ("google", "open-meteo")
OPEN_METEO_FIELDS = {
    "temperature_2m": "temperature_c",
    "relative_humidity_2m": "humidity_pct",
    "dew_point_2m": "dew_point_c",
    "apparent_temperature": "feels_like_c",
    "precipitation": "precipitation_mm",
    "precipitation_probability": "precipitation_probability_pct",
    "wind_speed_10m": "wind_kmh",
    "wind_gusts_10m": "wind_gust_kmh",
    "wind_direction_10m": "wind_direction_deg",
    "pressure_msl": "pressure_hpa",
    "cloud_cover": "cloud_pct",
    "et0_fao_evapotranspiration": "et0_mm",
    "shortwave_radiation": "solar_w_m2",
    "weather_code": "weather_code",
}


def utc_now():
    return datetime.now(timezone.utc)


def parse_time(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result.astimezone(timezone.utc)


def location_key(plot):
    if plot.latitude is None or plot.longitude is None:
        return None
    return (round(plot.latitude, 5), round(plot.longitude, 5))


def indian_region(latitude, longitude):
    # Broad geographic bounds, including the island territories.
    return 6 <= latitude <= 38 and 68 <= longitude <= 98


def fetch_json(url, parameters, headers=None):
    request = Request(f"{url}?{urlencode(parameters)}", headers={"Accept": "application/json", **(headers or {})})
    try:
        with urlopen(request, timeout=10) as response:
            return json.load(response)
    except HTTPError as error:
        raise RuntimeError(f"Provider returned HTTP {error.code}") from None
    except (URLError, TimeoutError, OSError):
        raise RuntimeError("Provider could not be reached") from None


def valid_rows(rows):
    if not rows or len(rows) != FORECAST_HOURS:
        raise ValueError("Incomplete hourly forecast")
    times = [parse_time(row["valid_at"]) for row in rows]
    if any(right - left != timedelta(hours=1) for left, right in zip(times, times[1:])):
        raise ValueError("Forecast hours are not consecutive")
    for row in rows:
        if row.get("temperature_c") is None:
            raise ValueError("Forecast temperature is missing")
        for value in row.values():
            if isinstance(value, (int, float)) and not math.isfinite(value):
                raise ValueError("Invalid forecast value")
    return rows


def google_hourly(latitude, longitude, api_key):
    params = {"location.latitude": latitude, "location.longitude": longitude,
              "hours": FORECAST_HOURS, "pageSize": 24, "unitsSystem": "METRIC"}
    rows = []
    for _ in range(3):
        result = fetch_json("https://weather.googleapis.com/v1/forecast/hours:lookup", params,
                            {"X-Goog-Api-Key": api_key})
        for hour in result["forecastHours"]:
            precipitation = hour.get("precipitation") or {}
            wind = hour.get("wind") or {}
            rows.append({
                "valid_at": parse_time(hour["interval"]["startTime"]).isoformat(),
                "temperature_c": (hour.get("temperature") or {}).get("degrees"),
                "feels_like_c": (hour.get("feelsLikeTemperature") or {}).get("degrees"),
                "dew_point_c": (hour.get("dewPoint") or {}).get("degrees"),
                "humidity_pct": hour.get("relativeHumidity"),
                "precipitation_mm": (precipitation.get("qpf") or {}).get("quantity"),
                "precipitation_probability_pct": (precipitation.get("probability") or {}).get("percent"),
                "wind_kmh": (wind.get("speed") or {}).get("value"),
                "wind_gust_kmh": (wind.get("gust") or {}).get("value"),
                "wind_direction_deg": (wind.get("direction") or {}).get("degrees"),
                "pressure_hpa": (hour.get("airPressure") or {}).get("meanSeaLevelMillibars"),
                "cloud_pct": hour.get("cloudCover"),
                "condition": ((hour.get("weatherCondition") or {}).get("description") or {}).get("text"),
                "uv_index": hour.get("uvIndex"),
            })
        token = result.get("nextPageToken")
        if not token:
            break
        params["pageToken"] = token
    return {"issued_at": None, "hours": valid_rows(rows)}


def open_meteo_hourly(latitude, longitude):
    result = fetch_json("https://api.open-meteo.com/v1/forecast", {
        "latitude": latitude, "longitude": longitude, "hourly": ",".join(OPEN_METEO_FIELDS),
        "forecast_hours": FORECAST_HOURS, "timezone": "GMT", "temperature_unit": "celsius",
        "wind_speed_unit": "kmh", "precipitation_unit": "mm",
    })
    hourly = result["hourly"]
    rows = []
    times = hourly["time"]
    for index, valid_at in enumerate(times):
        row = {"valid_at": parse_time(valid_at).isoformat()}
        for field, name in OPEN_METEO_FIELDS.items():
            values = hourly.get(field)
            row[name] = values[index] if values is not None else None
        rows.append(row)
    return {"issued_at": None, "hours": valid_rows(rows)}


class WeatherService:
    def __init__(self, storage):
        self.storage = storage
        self.lock = threading.Lock()

    def google_key(self):
        key = os.environ.get("GOOGLE_WEATHER_API_KEY", "").strip()
        if key:
            return key
        for path in (self.storage.path.parent / ".env", self.storage.path.parent.parent / ".env"):
            try:
                for line in path.read_text(encoding="utf-8-sig").splitlines():
                    name, _, value = line.partition("=")
                    if name.strip() == "GOOGLE_WEATHER_API_KEY":
                        key = value.strip().strip('"\'')
                        if key:
                            return key
            except OSError:
                continue
        return ""

    def snapshot(self):
        now = utc_now()
        self.storage.expire_google_weather((now - timedelta(hours=1)).isoformat())
        location = location_key(self.storage.get_plot())
        if not location or not indian_region(*location):
            return {"location": None, "providers": [], "refreshing": self.lock.locked()}
        providers = []
        for provider in PROVIDERS:
            row = self.storage.weather_cache(provider, *location)
            forecast = row.get("forecast")
            fetched_at = row.get("fetched_at")
            age = max(0, int((now - parse_time(fetched_at)).total_seconds())) if fetched_at else None
            current_hour = now.replace(minute=0, second=0, microsecond=0)
            has_future = bool(forecast and parse_time(forecast["hours"][-1]["valid_at"]) >= current_hour)
            state = "unavailable"
            if forecast:
                state = "fresh" if age < REFRESH_MINUTES * 60 and not row.get("error") and has_future else "cached"
                if not has_future:
                    state = "expired"
            elif provider == "google" and not self.google_key():
                state = "needs_key"
            providers.append({"provider": provider, "state": state, "fetched_at": fetched_at,
                              "age_seconds": age, "last_attempt": row.get("last_attempt"),
                              "error": row.get("error"), "forecast": forecast})
        return {"location": {"latitude": location[0], "longitude": location[1]},
                "providers": providers, "refreshing": self.lock.locked()}

    def refresh(self, force=False):
        if not self.lock.acquire(blocking=False):
            return
        try:
            self.storage.expire_google_weather((utc_now() - timedelta(hours=1)).isoformat())
            location = location_key(self.storage.get_plot())
            if not location or not indian_region(*location):
                return
            for provider in PROVIDERS:
                key = self.google_key() if provider == "google" else None
                if provider == "google" and not key:
                    continue
                now = utc_now()
                row = self.storage.weather_cache(provider, *location)
                attempt = row.get("last_attempt")
                fetched = row.get("fetched_at")
                if attempt and now - parse_time(attempt) < timedelta(minutes=1 if force else RETRY_MINUTES):
                    continue
                if fetched and not force and now - parse_time(fetched) < timedelta(minutes=REFRESH_MINUTES):
                    continue
                try:
                    forecast = google_hourly(*location, key) if provider == "google" else open_meteo_hourly(*location)
                    self.storage.save_weather(provider, *location, now.isoformat(), forecast=forecast)
                except RuntimeError as error:
                    self.storage.save_weather(provider, *location, now.isoformat(), error=str(error))
                except (KeyError, TypeError, ValueError, IndexError):
                    self.storage.save_weather(provider, *location, now.isoformat(), error="Provider returned an incomplete or invalid forecast")
        finally:
            self.lock.release()
