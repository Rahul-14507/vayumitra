import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))
from hardware_diagnostics import HardwareDiagnostics


class HardwareDiagnosticsTests(unittest.TestCase):
    def test_waiting_live_stale_and_raw_values(self):
        diagnostics = HardwareDiagnostics("uno-q")
        with patch("hardware_diagnostics.webcam_devices", return_value=[]):
            self.assertEqual(diagnostics.snapshot()["state"], "waiting")
            # Firmware contract v1, sequence and uptime, four ADCs, rain input,
            # pulse counts, echo, BME registers, OLED address, modem response, and DHT11 fallback.
            diagnostics.record(1, 7, 14000, 2000, 123, 456, 789, 1000, 1, 2, 5,
                               10000, 0x76, 420000, 510000, 32000, 0x3C, 1, -1, -1)
            snapshot = diagnostics.snapshot()
            devices = {device["id"]: device for device in snapshot["devices"]}
            self.assertEqual(snapshot["source"], "hardware")
            self.assertEqual(snapshot["state"], "live")
            self.assertEqual(devices["soil_shallow"]["status"], "unverified")
            self.assertEqual(devices["soil_shallow"]["readings"][0]["value"], 123)
            self.assertEqual(devices["bme280"]["status"], "detected")
            self.assertEqual(devices["dht11"]["status"], "standby")
            self.assertEqual(devices["ultrasonic"]["readings"][0]["value"], 10000)
            self.assertEqual(devices["pump"]["status"], "disabled")
            with patch("hardware_diagnostics.time.monotonic", return_value=diagnostics.received_monotonic + 9):
                stale = diagnostics.snapshot()
            self.assertEqual(stale["state"], "stale")
            self.assertEqual(stale["devices"][0]["readings"], [])

    def test_missing_devices_and_rejected_frame(self):
        diagnostics = HardwareDiagnostics("uno-q")
        diagnostics.record(1, 1, 2000, 2000, 0, 4095, 0, 0, 1, 0, 0,
                           0, 0, -1, -1, -1, 0, 0, 27, 64)
        with patch("hardware_diagnostics.webcam_devices", return_value=[]):
            devices = {d["id"]: d for d in diagnostics.snapshot()["devices"]}
        for key in ("bme280", "oled", "sim800l", "ultrasonic"):
            self.assertEqual(devices[key]["status"], "no_response")
        self.assertEqual(devices["dht11"]["status"], "detected")
        self.assertEqual(devices["dht11"]["readings"][0]["value"], 27)
        self.assertEqual(devices["dht11"]["readings"][1]["value"], 64)
        self.assertEqual(devices["flow"]["status"], "unverified")
        with self.assertRaises(ValueError):
            diagnostics.record(1, 2)
        self.assertEqual(diagnostics.snapshot()["sequence"], 1)
        self.assertEqual(HardwareDiagnostics("local").snapshot()["state"], "local")


if __name__ == "__main__":
    unittest.main()
