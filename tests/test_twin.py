import math
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from models import PlotConfig, SimulatorConfig
from simulator import simulate_readings
from twin import align_forecast, build_twin, daily_et0, extraterrestrial_radiation, soil_step, simulate_water_balance


class TwinTests(unittest.TestCase):
    def test_water_balance_hand_cases(self):
        # 0.4 m soil at 30%, 15%, 45% gives FC=120, WP=60, SAT=180 mm.
        water, et, drain, runoff = soil_step(120, 0, 0, 2, 120, 60, 180)
        self.assertEqual((water, et, drain, runoff), (118, 2, 0, 0))
        water, et, drain, runoff = soil_step(72, 0, 0, 3, 120, 60, 180)
        self.assertEqual((water, et, drain, runoff), (71, 1, 0, 0))
        water, et, drain, runoff = soil_step(100, 0, 10, 2, 120, 60, 180)
        self.assertEqual((water, et, drain, runoff), (108, 2, 0, 0))
        water, et, drain, runoff = soil_step(120, 100, 0, 0, 120, 60, 180)
        self.assertAlmostEqual(water, 175.2)
        self.assertAlmostEqual(drain, 4.8)
        self.assertEqual(runoff, 40)
        self.assertAlmostEqual(120 + 100, water + et + drain + runoff)

    def test_et0_formula_units(self):
        day = datetime(2026, 3, 21).date()
        radiation_mm = extraterrestrial_radiation(day, 19)
        self.assertGreater(radiation_mm, 12)
        self.assertLess(radiation_mm, 16)
        self.assertAlmostEqual(daily_et0([20, 30], day, 19), 0.0023 * 42.8 * math.sqrt(10) * radiation_mm)

    def test_half_hour_alignment_conserves_rain(self):
        start = datetime(2026, 1, 1, 0, 30, tzinfo=timezone.utc)
        base = start - timedelta(minutes=30)
        rows = [{"valid_at": (base + timedelta(hours=index)).isoformat(), "temperature_c": 25,
                 "precipitation_mm": 2 if index == 1 else 4} for index in range(72)]
        aligned = align_forecast(rows, start, start + timedelta(hours=2), 19, 74)
        self.assertEqual(len(aligned), 2)
        self.assertAlmostEqual(aligned[0]["rain_mm"], 3.0)
        self.assertAlmostEqual(aligned[1]["rain_mm"], 4.0)

    def test_risks_and_mass_conservation(self):
        plot = PlotConfig()
        hour = {"start_at": "2026-01-01T00:30:00+00:00", "valid_at": "2026-01-01T01:30:00+00:00",
                "temperature_c": 36, "rain_mm": 0, "et0_mm": 2}
        row = simulate_water_balance(plot, 16, [hour])[0]
        self.assertEqual(row["risks"]["heat"], "high")
        self.assertEqual(row["risks"]["drought"], "high")
        self.assertAlmostEqual(64, row["soil_water_mm"] + row["actual_et_mm"] + row["drainage_mm"] + row["runoff_mm"])
        wet = simulate_water_balance(plot, 30, [{**hour, "rain_mm": 100}])[0]
        self.assertEqual(wet["risks"]["waterlogging"], "high")

    def test_dual_provider_common_horizon(self):
        now = datetime(2026, 1, 1, 0, 10, tzinfo=timezone.utc)
        plot = PlotConfig(latitude=19, longitude=74)
        sample = {"id": 1, "observed_at": now.isoformat(), "source": "mock", "readings": [
            {"sensor_id": name, "value": 25, "quality": "simulated"} for name in ("soil_moisture_shallow", "soil_moisture_deep")
        ]}
        rows = []
        for name, offset in (("google", 30), ("open-meteo", 0)):
            records = [{"valid_at": (now.replace(minute=offset) + timedelta(hours=i)).isoformat(),
                        "temperature_c": 25 + math.sin(i * math.pi / 12), "precipitation_mm": 0} for i in range(72)]
            rows.append({"provider": name, "state": "fresh", "fetched_at": now.isoformat(), "age_seconds": 0, "forecast": {"hours": records}})
        weather = {"location": {"latitude": 19, "longitude": 74}, "providers": rows}
        result = build_twin(plot, sample, weather, now)
        self.assertTrue(result["comparable"])
        first, second = result["providers"]
        self.assertEqual(first["start_at"], second["start_at"])
        self.assertEqual(first["end_at"], second["end_at"])
        self.assertEqual(first["hours"], second["hours"])
        self.assertGreater(first["hours"], 65)
        self.assertIn("risk_range", first["timeline"][0])
        revised_sample = {**sample, "readings": [
            reading.model_dump() for reading in simulate_readings(plot, SimulatorConfig(), 0)
        ]}
        revised_result = build_twin(plot, revised_sample, weather, now)
        self.assertTrue(revised_result["comparable"])
        self.assertEqual(revised_result["status"], "ready")
        rows[0]["forecast"] = None
        rows[0]["state"] = "unavailable"
        fallback = build_twin(plot, sample, weather, now)
        self.assertFalse(fallback["comparable"])
        self.assertEqual(fallback["providers"][1]["status"], "ready")


if __name__ == "__main__":
    unittest.main()
