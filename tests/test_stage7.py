import math
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from models import PlotConfig, SimulatorConfig
from storage import Storage
from twin import RootZone, align_forecast, assimilate, build_twin, simulate_water_balance
from twin_et import LocalClimate, hourly_observations


NOW = datetime(2026, 12, 22, 10, 30, tzinfo=timezone.utc)


def reading(sensor, value, quality="simulated", **fields):
    return {"sensor_id": sensor, "value": value, "quality": quality, **fields}


def sample(index, timestamp, shallow=None, deep=None, extra=(), events=(), run_id=1, connectivity="wifi", interval=300):
    return {"id": index + 1, "sequence": index, "observed_at": timestamp.isoformat(), "source": "mock",
            "run_id": run_id, "interval_seconds": interval, "connectivity": connectivity, "events": list(events),
            "readings": [reading("soil_moisture_shallow", shallow, "simulated" if shallow is not None else "missing"),
                         reading("soil_moisture_deep", deep, "simulated" if deep is not None else "missing"), *extra]}


def forecast(plot, rain=0, et0=None, state="fresh"):
    start = NOW.replace(minute=0)
    rows = [{"valid_at": (start + timedelta(hours=i)).isoformat(),
             "temperature_c": 26 + 5 * math.sin(i * math.pi / 12),
             "precipitation_mm": rain, "et0_mm": et0} for i in range(72)]
    return {"location": {"latitude": plot.latitude, "longitude": plot.longitude},
            "providers": [{"provider": "open-meteo", "state": state, "fetched_at": NOW.isoformat(),
                           "age_seconds": 0, "forecast": {"hours": rows}}]}


def atmospheric_history(humidity=55, pressure=1000, solar_peak_hour=12):
    history = []
    for i in range(24):
        start = NOW - timedelta(hours=24-i)
        hour = (start.hour + 5) % 24
        temperature = 26 + 6 * math.cos((hour - 15) * math.pi / 12)
        solar = max(0, 100 * math.cos((hour - solar_peak_hour) * math.pi / 12)) if 6 <= hour <= 18 else 0
        values = {"air_temperature": temperature, "air_humidity": humidity, "air_pressure": pressure, "solar_intensity": solar}
        history.append({"start_at": start.isoformat(), "readings": {
            key: {"average": value, "minimum": value, "maximum": value, "count": 60} for key, value in values.items()}})
    return history


class Stage7Tests(unittest.TestCase):
    def setUp(self):
        self.plot = PlotConfig(latitude=19, longitude=74, area_m2=100,
                               shallow_layer_fraction=0.25, shallow_probe_depth_m=0.05, deep_probe_depth_m=0.25)

    def test_layer_storage_mass_balance_and_demand(self):
        root = RootZone(self.plot)
        shallow_dry = sample(0, NOW, 18, 30)
        deep_dry = sample(0, NOW, 30, 18)
        a = build_twin(self.plot, shallow_dry, forecast(self.plot), NOW)
        b = build_twin(self.plot, deep_dry, forecast(self.plot), NOW)
        self.assertAlmostEqual(a["initial_moisture_pct"], 27)
        self.assertAlmostEqual(b["initial_moisture_pct"], 21)
        self.assertGreater(b["providers"][0]["summary"]["net_irrigation_need_l"],
                           a["providers"][0]["summary"]["net_irrigation_need_l"])
        water = root.from_vwc((18, 30))
        updated, actual_et, drain, runoff = root.step(water, 20, 3, 2)
        self.assertAlmostEqual(sum(water) + 23, sum(updated) + actual_et + drain + runoff)
        self.assertGreater(updated[0], water[0])
        # ET demand for a wet forecast is not equivalent to water the pump must supply.
        dry = build_twin(self.plot, deep_dry, forecast(self.plot, rain=0, et0=0.5), NOW)
        wet = build_twin(self.plot, deep_dry, forecast(self.plot, rain=3, et0=0.5), NOW)
        self.assertEqual(dry["providers"][0]["summary"]["crop_water_need_l"], wet["providers"][0]["summary"]["crop_water_need_l"])
        self.assertGreater(dry["providers"][0]["summary"]["net_irrigation_need_l"], wet["providers"][0]["summary"]["net_irrigation_need_l"])

    def test_measured_rain_and_flow_assimilated_once_without_bad_observations(self):
        plot = self.plot
        origin = NOW - timedelta(minutes=15)
        anchor = sample(0, origin, 21, 21, [reading("rain_gauge_distance", 25),
            reading("rainfall_increment", 0), reading("pump_on", 0)])
        measured = sample(1, origin + timedelta(minutes=5), None, None,
            [reading("rain_gauge_distance", 24), reading("rainfall_increment", 10),
             reading("pump_on", 1), reading("flow_interval_volume", 100), reading("flow_rate", 20), reading("flow_expected", 20)])
        reset = sample(2, origin + timedelta(minutes=10), None, None,
            [reading("rain_gauge_distance", 25), reading("rainfall_increment", 0), reading("pump_on", 0),
             reading("flow_rate", 4), reading("flow_interval_volume", 20)],
            [{"event_type": "rain_gauge", "details": {"action": "reset"}}])
        invalid = sample(3, NOW, None, None, [reading("rain_gauge_distance", 1, "invalid"),
            reading("rainfall_increment", None, "invalid"), reading("pump_on", 0)])
        climate = LocalClimate(plot.latitude, plot.longitude, NOW, [])
        state = assimilate(plot, [anchor, measured, reset, invalid], climate)
        self.assertEqual(state["measured_rain_mm"], 10)
        self.assertEqual(state["metered_irrigation_l"], 100)
        self.assertEqual(state["rain_gauge_invalid"], 1)
        self.assertEqual(state["uncertain_flow_intervals"], 1)
        self.assertEqual(state["confidence"], "low")
        self.assertTrue(all(layer["state"] == "model-estimated" for layer in state["layers"]))
        expected = 84 + 10 + 1 - state["estimated_actual_et_mm"] - state["drainage_mm"] - state["runoff_mm"]
        self.assertAlmostEqual(expected, state["root_water_mm"], places=2)
        result = build_twin(plot, invalid, forecast(plot), NOW, history=[anchor, measured, reset, measured])
        self.assertEqual(result["root_state"]["metered_irrigation_l"], 100)
        self.assertEqual(result["root_state"]["measured_rain_mm"], 10)
        self.assertEqual(result["providers"][0]["summary"]["rain_mm"], 0)

    def test_missing_suspect_and_large_residual_inputs(self):
        first = sample(0, NOW - timedelta(minutes=10), 24, 25)
        second = sample(1, NOW - timedelta(minutes=5), 24, None)
        third = sample(2, NOW, None, None)
        third["readings"][0] = reading("soil_moisture_shallow", 100, "suspect")
        result = build_twin(self.plot, third, forecast(self.plot), NOW, history=[first, second])
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["root_state"]["confidence"], "low")
        self.assertEqual(result["root_state"]["layers"][0]["observed_moisture_pct"], None)
        self.assertLess(result["initial_moisture_pct"], 30)
        no_anchor = build_twin(self.plot, third, forecast(self.plot), NOW)
        self.assertEqual(no_anchor["status"], "unavailable")
        new_run = {**third, "run_id": 2}
        self.assertEqual(build_twin(self.plot, new_run, forecast(self.plot), NOW, history=[first, second])["status"], "unavailable")
        jump = sample(1, NOW, 45, 25)
        correction = build_twin(self.plot, jump, forecast(self.plot), NOW, history=[first])["root_state"]
        self.assertGreater(correction["large_residuals"], 0)
        self.assertLess(correction["layers"][0]["estimated_moisture_pct"], 40)
        stale = sample(0, NOW - timedelta(hours=3), 25, 25)
        self.assertEqual(build_twin(self.plot, stale, forecast(self.plot), NOW)["status"], "unavailable")

    def test_offline_climate_consumes_atmospheric_and_relative_light(self):
        latest = sample(0, NOW, 20, 22, connectivity="offline")
        dry_history = atmospheric_history(humidity=40, pressure=900, solar_peak_hour=10)
        humid_history = atmospheric_history(humidity=80, pressure=900, solar_peak_hour=10)
        changed_pressure = atmospheric_history(humidity=40, pressure=1050, solar_peak_hour=10)
        changed_solar = atmospheric_history(humidity=40, pressure=900, solar_peak_hour=15)
        a = build_twin(self.plot, latest, forecast(self.plot), NOW, hourly=dry_history)
        b = build_twin(self.plot, latest, forecast(self.plot), NOW, hourly=humid_history)
        c = build_twin(self.plot, latest, forecast(self.plot), NOW, hourly=changed_pressure)
        d = build_twin(self.plot, latest, forecast(self.plot), NOW, hourly=changed_solar)
        self.assertEqual(a["providers"][0]["provider"], "local")
        self.assertEqual(a["providers"][0]["hours"], 24)
        self.assertEqual(a["providers"][0]["confidence"], "low")
        self.assertEqual(a["local_et"]["method"], "local-estimated-penman-monteith")
        self.assertGreater(a["local_et"]["daily_et0_mm"], b["local_et"]["daily_et0_mm"])
        self.assertNotEqual(a["local_et"]["daily_et0_mm"], c["local_et"]["daily_et0_mm"])
        self.assertEqual(a["local_et"]["daily_et0_mm"], d["local_et"]["daily_et0_mm"])
        self.assertNotEqual([row["et0_mm"] for row in a["providers"][0]["timeline"]],
                            [row["et0_mm"] for row in d["providers"][0]["timeline"]])
        partial = sample(0, NOW, 20, 20, [reading("air_temperature", 27)], connectivity="offline")
        partial_result = build_twin(self.plot, partial, forecast(self.plot), NOW)
        self.assertEqual(partial_result["local_et"]["method"], "local-hargreaves")
        self.assertEqual(partial_result["local_et"]["confidence"], "low")
        self.assertGreater(partial_result["providers"][0]["summary"]["net_irrigation_need_l"], 0)
        self.assertIn("unknown", partial_result["providers"][0]["rain_assumption"])
        no_weather = build_twin(self.plot, latest, {"location": None, "providers": []}, NOW)
        self.assertEqual(no_weather["local_et"]["method"], "assumed-4mm-day")

    def test_reference_et_alignment_and_cached_forecasts(self):
        start = NOW
        rows = forecast(self.plot, rain=2, et0=0.6)["providers"][0]["forecast"]["hours"]
        hours = align_forecast(rows, start, start + timedelta(hours=2), 19, 74)
        self.assertEqual(len(hours), 2)
        self.assertAlmostEqual(sum(row["rain_mm"] for row in hours), 4)
        self.assertAlmostEqual(sum(row["et0_mm"] for row in hours), 1.2)
        self.assertTrue(all(row["et_method"] == "provider-et0" for row in hours))
        rows[1]["et0_mm"] = None
        fallback = align_forecast(rows, start, start + timedelta(hours=1), 19, 74)
        self.assertEqual(fallback[0]["et_method"], "forecast-hargreaves")
        latest = sample(0, NOW, 25, 25)
        cached = build_twin(self.plot, latest, forecast(self.plot, state="cached"), NOW)
        self.assertEqual(cached["providers"][0]["weather_state"], "cached")
        expired = build_twin(self.plot, latest, forecast(self.plot, state="expired"), NOW)
        self.assertEqual(expired["providers"][-1]["provider"], "local")

    def test_storage_history_isolated_by_simulation_run_and_hourly_weather(self):
        with tempfile.TemporaryDirectory() as directory:
            storage = Storage(Path(directory) / "test.sqlite3")
            storage.initialize()
            storage.update_plot(self.plot)
            for _ in range(5):
                storage.sample_mock()
            now = datetime.now(timezone.utc)
            plot, history, hourly = storage.get_twin_inputs(now)
            self.assertEqual(len(history), 5)
            self.assertEqual(hourly[-1]["readings"]["air_temperature"]["count"], 5)
            twin = build_twin(plot, history[0], {"location": None, "providers": []}, now, history=history, hourly=hourly)
            self.assertEqual(twin["status"], "ready")
            storage.save_twin_runs(twin)
            storage.update_simulator(SimulatorConfig(profile="dry"))
            self.assertEqual(storage.get_twin_inputs(now)[1], [])
            storage.sample_mock()
            self.assertEqual(len(storage.get_twin_inputs(datetime.now(timezone.utc))[1]), 1)


if __name__ == "__main__":
    unittest.main()
