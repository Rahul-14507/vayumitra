import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from hardware_diagnostics import HardwareDiagnostics
from overview import field_weather, overview_snapshot
from storage import Storage


class OverviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.storage = Storage(Path(temporary.name) / "plot.sqlite")
        self.storage.initialize()

    def test_field_forecast_requires_confirmed_fresh_probes(self):
        hardware = HardwareDiagnostics("uno-q")
        hardware.record(1, 7, 14000, 2000, 500, 800, 500, 0, 1, 0, 0,
                        0, 0, -1, -1, -1, 0, 0, 27, 64)
        now = datetime.now(timezone.utc)
        self.storage.sample_mock(now)
        weather = {"location": None, "providers": []}

        snapshot = hardware.snapshot()
        preview = overview_snapshot(self.storage, snapshot, weather, now)
        self.assertEqual(preview["soil"]["estimate_pct"], 22.5)
        self.assertEqual(preview["forecast_source"], "simulator")
        self.assertEqual(preview["weather"]["local"]["temperature_c"], 27)

        self.storage.update_plot_fields({"soil_calibration_confirmed": True})
        field = overview_snapshot(self.storage, snapshot, weather, now)
        self.assertEqual(field["forecast_source"], "field")
        self.assertEqual(field["forecast"]["provider"], "local")
        self.assertEqual(len(field["forecast"]["hours"]), 24)
        self.assertIsNone(self.storage.get_irrigation_status(now)["plan"])

        stale = overview_snapshot(self.storage, {**snapshot, "state": "stale"}, weather, now)
        self.assertIsNone(stale["soil"]["estimate_pct"])
        self.assertEqual(stale["forecast_source"], "simulator")

    def test_current_weather_preserves_api_and_ground_observations(self):
        start = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
        now = start + timedelta(minutes=15)
        air = {"temperature_c": 29, "humidity_pct": None}
        rows = [{"valid_at": start.isoformat(), "temperature_c": 26, "humidity_pct": 70},
                {"valid_at": (start + timedelta(hours=1)).isoformat(), "temperature_c": 28}]
        weather = {"providers": [{"provider": "open-meteo", "state": "fresh", "forecast": {"hours": rows}}]}

        result = field_weather(weather, now, air, now)
        self.assertEqual(result["local"]["temperature_c"], 29)
        self.assertEqual(result["current"]["temperature_c"], 26)
        self.assertEqual(result["upcoming"]["temperature_c"], 28)
        self.assertTrue(result["paired"])
