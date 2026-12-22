import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from models import PlotConfig, SimulatorConfig
from simulator import simulate_sample
from storage import SCHEMA_VERSION, Storage


def observations(plot, settings, step):
    readings, events = simulate_sample(plot, settings, step)
    return {reading.sensor_id: reading for reading in readings}, events


class SimulatorTests(unittest.TestCase):
    def test_environment_and_faults_are_reproducible(self):
        plot = PlotConfig()
        for profile in ("normal", "dry", "hot", "heavy-rain"):
            settings = SimulatorConfig(profile=profile)
            self.assertEqual(simulate_sample(plot, settings, 12), simulate_sample(plot, settings, 12))
        baseline, _ = observations(plot, SimulatorConfig(), 12)
        alternate, _ = observations(plot, SimulatorConfig(seed=123), 12)
        self.assertNotEqual(baseline["soil_moisture_shallow"].value, alternate["soil_moisture_shallow"].value)
        self.assertNotIn("soil_temperature", baseline)
        self.assertEqual(baseline["soil_moisture_shallow"].depth_m, 0.1)
        self.assertEqual(baseline["soil_moisture_deep"].depth_m, 0.3)
        self.assertIsNotNone(baseline["soil_moisture_shallow"].raw_value)
        night, _ = observations(plot, SimulatorConfig(), 14 * 360)
        self.assertEqual(night["solar_intensity"].value, 0)
        self.assertGreater(baseline["solar_intensity"].value, 0)
        dry, _ = observations(plot, SimulatorConfig(profile="dry"), 12)
        self.assertGreater(dry["soil_moisture_deep"].value, dry["soil_moisture_shallow"].value)

        for fault, quality in (("missing", "missing"), ("noisy", "suspect"), ("drifting", "suspect")):
            settings = SimulatorConfig(sensor_fault=fault, fault_sensor="soil_moisture_deep", connectivity="offline")
            readings, events = observations(plot, settings, 0)
            self.assertEqual(readings["soil_moisture_deep"].quality, quality)
            self.assertEqual(readings["soil_moisture_deep"].quality_reason, fault)
            self.assertEqual(readings["soil_moisture_shallow"].quality, "simulated")
            self.assertEqual(readings["soil_moisture_deep"].value is None, fault == "missing")
            self.assertIn("sensor_fault", [event.event_type for event in events])
            self.assertIn("connectivity", [event.event_type for event in events])

    def test_rain_increment_geometry_cadence_and_reset(self):
        plot = PlotConfig(rain_catchment_area_cm2=100, rain_storage_area_cm2=50)
        settings = SimulatorConfig(profile="heavy-rain")
        baseline, _ = observations(plot, settings, 0)
        self.assertEqual(baseline["rainfall_increment"].value, 0)
        between, _ = observations(plot, settings, 1)
        self.assertEqual(between["rain_gauge_relay_on"].value, 0)
        self.assertIsNone(between["rainfall_increment"].value)
        self.assertEqual(between["rainfall_increment"].quality, "not_sampled")
        for step in (30, 60, 90):
            measured, _ = observations(plot, settings, step)
            self.assertAlmostEqual(measured["rainfall_increment"].value, 3)
            self.assertEqual(measured["rain_gauge_relay_on"].value, 1)
            self.assertAlmostEqual(measured["rain_gauge_distance"].value, 25 - step / 50)
        final, events = observations(plot, settings, 90)
        self.assertEqual(final["rain_detected"].value, 0)
        self.assertIn("end", [event.details.get("action") for event in events])
        reset, events = observations(plot, settings, 180)
        self.assertEqual(reset["rainfall_increment"].value, 0)
        self.assertIn("reset", [event.details.get("action") for event in events])
        overflow, _ = observations(PlotConfig(rain_empty_distance_cm=3.1), settings, 30)
        self.assertEqual(overflow["rainfall_increment"].quality, "invalid")
        self.assertIsNone(overflow["rainfall_increment"].value)

    def test_flow_anomalies_and_pulse_accounting(self):
        plot = PlotConfig(irrigation_capacity_l_per_hour=600, flow_pulses_per_litre=60)
        for fault, expected_rate, step in (
            ("none", 10, 3), ("low-flow", 3.5, 3), ("no-flow", 0, 3),
            ("high-flow", 16, 3), ("unexpected-flow", 2.5, 0),
        ):
            settings = SimulatorConfig(flow_fault=fault)
            readings, events = observations(plot, settings, step)
            self.assertEqual(readings["pump_on"].value, int(step == 3))
            self.assertAlmostEqual(readings["flow_rate"].value, expected_rate)
            self.assertAlmostEqual(readings["flow_interval_volume"].value, expected_rate / 6, places=5)
            ground_truth = next(event for event in events if event.event_type == "flow_condition")
            self.assertEqual(ground_truth.details["label"], "normal" if fault == "none" else fault)
            intervals = [observations(plot, settings, i)[0] for i in range(75)]
            total = sum(item["flow_rate"].raw_value for item in intervals)
            self.assertEqual(intervals[-1]["flow_total_volume"].raw_value, total)
            self.assertAlmostEqual(intervals[-1]["flow_total_volume"].value, total / 60, places=5)
        stopped, events = observations(plot, SimulatorConfig(), 15)
        self.assertEqual(stopped["pump_on"].value, 0)
        self.assertEqual(stopped["flow_rate"].value, 0)
        self.assertTrue(any(event.event_type == "pump" and event.details["state"] == "off" for event in events))


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "test.sqlite"
        self.storage = Storage(self.path)

    def test_migrate_v3_preserving_history_settings_and_cache(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("""
                CREATE TABLE plots (id INTEGER PRIMARY KEY, config TEXT NOT NULL);
                CREATE TABLE simulator (plot_id INTEGER PRIMARY KEY REFERENCES plots(id), config TEXT NOT NULL, step INTEGER NOT NULL);
                CREATE TABLE samples (id INTEGER PRIMARY KEY, plot_id INTEGER NOT NULL REFERENCES plots(id),
                    observed_at TEXT NOT NULL, source TEXT NOT NULL, profile TEXT, sequence INTEGER, interval_seconds INTEGER);
                CREATE TABLE readings (sample_id INTEGER NOT NULL REFERENCES samples(id) ON DELETE CASCADE,
                    sensor_id TEXT NOT NULL, value REAL NOT NULL, unit TEXT NOT NULL, quality TEXT NOT NULL,
                    PRIMARY KEY (sample_id, sensor_id));
                CREATE TABLE weather_cache (provider TEXT NOT NULL, latitude REAL NOT NULL, longitude REAL NOT NULL,
                    fetched_at TEXT, forecast TEXT, last_attempt TEXT, error TEXT, PRIMARY KEY(provider, latitude, longitude));
                CREATE TABLE twin_runs (provider TEXT NOT NULL, latitude REAL NOT NULL, longitude REAL NOT NULL,
                    generated_at TEXT NOT NULL, forecast_fetched_at TEXT NOT NULL, expires_at TEXT,
                    result TEXT NOT NULL, PRIMARY KEY(provider, latitude, longitude));
                INSERT INTO samples VALUES (1, 1, '2026-01-01T00:00:00+00:00', 'mock', 'dry', 17, 10);
                INSERT INTO readings VALUES (1, 'soil_temperature', 23.5, 'C', 'simulated');
                INSERT INTO weather_cache VALUES ('open-meteo', 19, 74, '2026-01-01', '{}', '2026-01-01', NULL);
                INSERT INTO twin_runs VALUES ('open-meteo', 19, 74, '2026-01-01', '2026-01-01', NULL, '{}');
                PRAGMA user_version = 3;
            """)
            db.execute("INSERT INTO plots VALUES (?, ?)", (1, json.dumps({"name": "Existing", "root_depth_m": 0.2, "latitude": 19, "longitude": 74, "budget_inr": 350})))
            db.execute("INSERT INTO simulator VALUES (?, ?, ?)", (1, json.dumps({"profile": "dry", "seed": 12, "enabled": True}), 18))
        self.storage.initialize()
        self.storage.initialize()
        plot = self.storage.get_plot()
        self.assertEqual((plot.name, plot.root_depth_m, plot.budget_inr), ("Existing", 0.2, 350))
        old = self.storage.get_samples(1)[0]
        self.assertEqual((old["id"], old["contract_version"], old["sequence"], old["source"]), (1, 1, 17, "mock"))
        self.assertEqual(old["readings"][0]["value"], 23.5)
        self.assertEqual(old["events"], [])
        self.assertIsNone(old["run_id"])
        self.assertEqual(self.storage.get_simulator()["seed"], 12)
        self.storage.sample_mock()
        new, old = self.storage.get_samples(2)
        self.assertEqual(new["contract_version"], 2)
        self.assertEqual(new["sequence"], 0)
        self.assertEqual(old["id"], 1)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
            self.assertEqual(db.execute("SELECT count(*) FROM weather_cache").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM twin_runs").fetchone()[0], 1)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_sample_run_restart_pause_and_configuration(self):
        self.storage.initialize()
        settings = SimulatorConfig(profile="heavy-rain", flow_fault="no-flow", sensor_fault="missing", connectivity="sms-only")
        self.storage.update_simulator(settings)
        for _ in range(4):
            self.storage.sample_mock()
        latest = self.storage.get_samples(1)[0]
        run_id = latest["run_id"]
        self.assertEqual(latest["sequence"], 3)
        self.assertEqual(latest["connectivity"], "sms-only")
        missing = next(reading for reading in latest["readings"] if reading["sensor_id"] == settings.fault_sensor)
        self.assertIsNone(missing["value"])
        self.assertEqual(missing["quality"], "missing")
        self.assertEqual(next(reading["value"] for reading in latest["readings"] if reading["sensor_id"] == "pump_on"), 0)
        initial = self.storage.get_samples(4)[-1]
        self.assertIn("flow_condition", [event["event_type"] for event in initial["events"]])
        run = self.storage.get_simulation_run(run_id)
        self.assertEqual(run["simulator_config"]["flow_fault"], "no-flow")

        self.storage.update_simulator(settings.model_copy(update={"enabled": False}))
        self.storage.sample_mock()
        self.assertEqual(len(self.storage.get_samples(10)), 4)
        self.storage.update_simulator(settings)
        reopened = Storage(self.path)
        reopened.initialize()
        reopened.sample_mock()
        latest = reopened.get_samples(1)[0]
        self.assertEqual((latest["sequence"], latest["run_id"]), (4, run_id))
        reopened.update_plot_fields({"shallow_probe_depth_m": 0.12})
        reopened.sample_mock()
        new = reopened.get_samples(1)[0]
        self.assertEqual(new["sequence"], 0)
        self.assertNotEqual(new["run_id"], run_id)
        self.assertEqual(reopened.get_simulation_run(run_id)["plot_config"]["shallow_probe_depth_m"], 0.1)
        self.assertEqual(reopened.get_simulation_run(new["run_id"])["plot_config"]["shallow_probe_depth_m"], 0.12)


if __name__ == "__main__":
    unittest.main()
