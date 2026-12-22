import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from irrigation import build_schedule, window_seconds
from models import IrrigationPolicy, PlotConfig, PolicyUpdate, PumpCommand, SimulatorConfig
from pump_control import new_state
from storage import Storage
from twin import build_twin
from weather import parse_time


def bare_sample(now, shallow=18, deep=18):
    return {"id": 1, "observed_at": now.isoformat(), "source": "mock", "readings": [
        {"sensor_id": sensor, "value": value, "quality": "simulated"}
        for sensor, value in (("soil_moisture_shallow", shallow), ("soil_moisture_deep", deep), ("air_temperature", 28))
    ]}


def forecast(now, plot, rain=0):
    start = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
    rows = [{"valid_at": (start + timedelta(hours=i)).isoformat(), "temperature_c": 28,
             "precipitation_mm": rain, "et0_mm": 0.3} for i in range(72)]
    return {"location": {"latitude": plot.latitude, "longitude": plot.longitude}, "providers": [
        {"provider": "open-meteo", "state": "fresh", "fetched_at": now.isoformat(), "age_seconds": 0,
         "forecast": {"hours": rows}}]}


def request(identifier, action, now, expired=False):
    return PumpCommand(command_id=identifier, action=action,
                       issued_at=now - timedelta(seconds=60 if expired else 0),
                       expires_at=now + timedelta(seconds=-1 if expired else 60))


class ScheduleTests(unittest.TestCase):
    def test_compare_candidates_respect_capacity_budget_window_and_rest(self):
        now = datetime(2026, 12, 22, 0, 30, tzinfo=timezone.utc)  # 06 IST
        plot = PlotConfig(latitude=19, longitude=74, area_m2=10,
                          irrigation_capacity_l_per_hour=3600, water_available_l=75)
        soil = bare_sample(now)
        twin = build_twin(plot, soil, forecast(now, plot), now)
        policy = IrrigationPolicy(window_start_minute=360, window_end_minute=480,
                                  max_runtime_seconds=30, min_rest_seconds=30)
        state = new_state(now)
        state["used_l"] = 15
        schedule = build_schedule(plot, twin, policy, state, now)
        self.assertEqual(schedule["status"], "ready")
        self.assertEqual({item["strategy"] for item in schedule["alternatives"]},
                         {"no-action", "irrigate-now", "irrigate-later", "split-irrigation"})
        no_action = next(item for item in schedule["alternatives"] if item["strategy"] == "no-action")
        self.assertLess(schedule["recommended"]["score"], no_action["score"])
        self.assertLess(schedule["recommended"]["metrics"]["deficit_mm_hours"], no_action["metrics"]["deficit_mm_hours"])
        for option in schedule["alternatives"]:
            self.assertLessEqual(option["water_l"], 60)
            last_end = None
            for action in option["actions"]:
                start = parse_time(action["start_at"])
                self.assertLessEqual(action["duration_seconds"], 30)
                self.assertLessEqual(action["target_l"], plot.irrigation_capacity_l_per_hour * action["duration_seconds"] / 3600)
                self.assertGreaterEqual(window_seconds(start, policy), action["duration_seconds"])
                if last_end:
                    self.assertGreaterEqual(start, last_end + timedelta(seconds=30))
                last_end = start + timedelta(seconds=action["duration_seconds"])
        blocked = build_schedule(plot, twin, policy, {**state, "used_l": 75}, now)
        self.assertEqual(blocked["recommended"]["strategy"], "no-action")

    def test_rain_and_soil_state_change_water_decision(self):
        now = datetime(2026, 12, 22, 0, 30, tzinfo=timezone.utc)
        plot = PlotConfig(latitude=19, longitude=74, area_m2=10,
                          irrigation_capacity_l_per_hour=3600, water_available_l=300)
        soil = bare_sample(now, 22, 22)
        policy = IrrigationPolicy(max_runtime_seconds=120)
        dry = build_schedule(plot, build_twin(plot, soil, forecast(now, plot, 0), now), policy, new_state(now), now)
        rainy = build_schedule(plot, build_twin(plot, soil, forecast(now, plot, 10), now), policy, new_state(now), now)
        self.assertGreater(dry["recommended"]["water_l"], rainy["recommended"]["water_l"])
        self.assertEqual(rainy["recommended"]["strategy"], "no-action")
        wet = build_twin(plot, bare_sample(now, 38, 38), forecast(now, plot, 0), now)
        self.assertEqual(build_schedule(plot, wet, policy, new_state(now), now)["recommended"]["strategy"], "no-action")


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.storage = Storage(Path(self.temp.name) / "test.sqlite")
        self.storage.initialize()
        self.plot = PlotConfig(latitude=19, longitude=74, area_m2=10,
                               irrigation_capacity_l_per_hour=3600, water_available_l=100)
        self.storage.update_plot(self.plot)
        self.settings = SimulatorConfig(profile="dry", connectivity="offline")
        self.storage.update_simulator(self.settings)
        self.policy = IrrigationPolicy(max_runtime_seconds=30, min_rest_seconds=10, no_flow_timeout_seconds=20)
        self.storage.update_irrigation_policy(PolicyUpdate(policy=self.policy))
        self.now = datetime(2026, 12, 22, 5, 30, tzinfo=timezone.utc)
        self.storage.sample_mock(self.now)

    def at(self, seconds):
        return self.now + timedelta(seconds=seconds)

    def sample(self, seconds):
        self.storage.sample_mock(self.at(seconds))
        return self.storage.get_irrigation_status(self.at(seconds))

    def cmd(self, identifier, action, seconds=0, expired=False):
        now = self.at(seconds)
        return self.storage.pump_command(request(identifier, action, now, expired), now)

    def status(self, seconds=0):
        return self.storage.get_irrigation_status(self.at(seconds))

    def plan(self, seconds=0):
        now = self.at(seconds)
        policy, state, run, _ = self.storage.get_schedule_context()
        plot, history, hourly = self.storage.get_twin_inputs(now)
        twin = build_twin(plot, history[0], {"location": None, "providers": []}, now, history=history, hourly=hourly)
        result = build_schedule(plot, twin, policy, state, now)
        result["automatic_eligible"] = True
        return self.storage.save_schedule(result, state["revision"], run, now)

    def test_auto_executes_due_plan_and_delivered_water_feeds_twin(self):
        plan = self.plan()
        self.assertTrue(plan["recommended"]["actions"])
        self.assertEqual(plan["recommended"]["actions"][0]["start_at"], self.now.isoformat())
        self.assertEqual(self.sample(10)["phase"], "auto-running")
        self.assertEqual(self.sample(20)["used_l"], 10)
        self.sample(30)
        status = self.sample(40)
        self.assertEqual(status["phase"], "idle")
        self.assertEqual(status["last_reason"], "target-reached")
        self.assertAlmostEqual(status["recent_runs"][0]["delivered_l"], 30)
        self.assertEqual(status["recent_runs"][0]["plan_id"], plan["id"])
        self.assertEqual(self.sample(50)["phase"], "idle")  # consumed plan cannot restart
        plot, history, hourly = self.storage.get_twin_inputs(self.at(50))
        twin = build_twin(plot, history[0], {"location": None, "providers": []}, self.at(50), history=history, hourly=hourly)
        self.assertEqual(twin["root_state"]["metered_irrigation_l"], 30)
        self.assertEqual(twin["root_state"]["mass_balance_residual_mm"], 0)
        self.assertGreater(twin["root_state"]["layers"][0]["estimated_moisture_pct"], 18)
        self.assertLess(twin["providers"][0]["summary"]["next_24h_irrigation_need_l"], plan["demand_l"])

    def test_manual_override_persists_on_connectivity_change_and_stop(self):
        self.plan()
        self.assertEqual(self.sample(10)["phase"], "auto-running")
        self.sample(20)
        response = self.cmd("override", "start", 20)
        self.assertTrue(response["accepted"])
        self.assertEqual(response["reason"], "manual-override")
        self.assertEqual(self.status(20)["active_run"]["runtime_seconds"], 10)
        original_run = self.storage.get_simulator()["run_id"]
        self.storage.update_simulator(self.settings.model_copy(update={"connectivity": "sms-only"}))
        status = self.sample(25)
        self.assertEqual(status["phase"], "manual-running")
        self.assertEqual(status["mode"], "automatic")
        self.assertEqual(self.storage.get_simulator()["run_id"], original_run)
        self.assertEqual(self.storage.get_samples(1)[0]["connectivity"], "sms-only")
        self.assertTrue(self.cmd("stop", "stop", 26)["accepted"])
        self.assertEqual(self.status(26)["phase"], "idle")
        self.assertEqual(self.cmd("too-soon", "start", 27)["reason"], "minimum-rest-time")

    def test_stale_duplicate_emergency_fault_and_mode_confirmation(self):
        self.assertFalse(self.cmd("expired", "start", expired=True)["accepted"])
        first = self.cmd("manual", "start")
        self.assertTrue(first["accepted"])
        duplicate = self.cmd("manual", "start")
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(self.status()["active_run"]["id"], "manual")
        self.sample(10)
        self.assertTrue(self.cmd("emergency", "emergency-stop", 10)["accepted"])
        self.assertEqual(self.status(10)["phase"], "fault-locked")
        self.assertFalse(self.cmd("blocked", "start", 10)["accepted"])
        self.assertTrue(self.cmd("reset", "reset-fault", 10)["accepted"])
        self.assertEqual(self.status(10)["phase"], "idle")
        commercial = self.policy.model_copy(update={"profile": "commercial", "commercial_mode": "automatic"})
        with self.assertRaises(ValueError):
            self.storage.update_irrigation_policy(PolicyUpdate(policy=commercial), self.at(10))
        self.storage.update_irrigation_policy(PolicyUpdate(policy=commercial, confirm_mode_change=True), self.at(10))
        self.sample(20)
        self.assertEqual(self.cmd("commercial-start", "start", 20)["reason"], "commercial-automatic-mode")
        self.storage.update_simulator(self.settings.model_copy(update={"connectivity": "wifi"}))
        self.assertEqual(self.status(20)["mode"], "automatic")
        manual = commercial.model_copy(update={"commercial_mode": "manual"})
        self.storage.update_irrigation_policy(PolicyUpdate(policy=manual, confirm_mode_change=True), self.at(20))
        self.assertTrue(self.cmd("commercial-manual", "start", 20)["accepted"])

    def test_no_flow_runtime_and_restart_fail_off(self):
        self.assertTrue(self.cmd("manual", "start")["accepted"])
        self.storage.update_simulator(self.settings.model_copy(update={"flow_fault": "no-flow"}))
        self.assertEqual(self.sample(10)["phase"], "manual-running")
        stopped = self.sample(20)
        self.assertEqual(stopped["fault"], "no-flow")
        self.assertEqual(stopped["used_l"], 0)
        self.assertFalse(self.cmd("premature-reset", "reset-fault", 20)["accepted"])
        self.storage.update_simulator(self.settings)
        self.assertTrue(self.cmd("reset", "reset-fault", 20)["accepted"])
        self.sample(30)
        self.assertTrue(self.cmd("manual-2", "start", 30)["accepted"])
        self.sample(40)
        self.sample(50)
        stopped = self.sample(60)
        self.assertEqual(stopped["fault"], "maximum-runtime")
        self.assertEqual(stopped["used_l"], 30)
        self.assertTrue(self.cmd("reset-2", "reset-fault", 60)["accepted"])
        self.sample(70)
        self.assertTrue(self.cmd("manual-3", "start", 70)["accepted"])
        self.sample(80)
        reopened = Storage(self.storage.path)
        reopened.initialize()
        self.assertEqual(reopened.get_irrigation_status()["phase"], "fault-locked")
        self.assertEqual(reopened.get_irrigation_status()["fault"], "restart-fail-off")
        self.assertIsNone(reopened.get_irrigation_status()["active_run"])

    def test_expired_plan_and_daily_water_cap(self):
        plan = self.plan()
        self.assertIsNotNone(plan)
        # Sampling after expiry must not execute an old recommendation.
        self.assertEqual(self.sample(100)["phase"], "idle")
        # Update the budget; the old plan is invalidated and a new mock field begins.
        self.storage.update_plot_fields({"water_available_l": 5})
        self.sample(110)
        self.assertTrue(self.cmd("limited", "start", 110)["accepted"])
        result = self.sample(120)
        self.assertEqual(result["phase"], "idle")
        self.assertEqual(result["last_reason"], "water-allowance-exhausted")
        self.assertAlmostEqual(result["used_l"], 5)
        self.assertAlmostEqual(result["recent_runs"][0]["runtime_seconds"], 5)
        self.assertAlmostEqual(result["remaining_l"], 0)

    def test_high_flow_and_interrupted_sampling_lock_controller(self):
        self.assertTrue(self.cmd("manual", "start")["accepted"])
        self.storage.update_simulator(self.settings.model_copy(update={"flow_fault": "high-flow"}))
        stopped = self.sample(10)
        self.assertEqual(stopped["fault"], "high-flow")
        self.assertAlmostEqual(stopped["used_l"], 16)
        self.storage.update_simulator(self.settings)
        self.assertTrue(self.cmd("reset", "reset-fault", 10)["accepted"])
        self.sample(20)
        self.assertTrue(self.cmd("manual-after-reset", "start", 20)["accepted"])
        result = self.sample(60)
        self.assertEqual(result["fault"], "sampling-interrupted")
        self.assertAlmostEqual(result["used_l"], 16)

    def test_commercial_manual_mode_does_not_execute_automatic_plan(self):
        manual = self.policy.model_copy(update={"profile": "commercial", "commercial_mode": "manual"})
        self.storage.update_irrigation_policy(PolicyUpdate(policy=manual, confirm_mode_change=True), self.now)
        self.assertTrue(self.plan()["recommended"]["actions"])
        self.assertEqual(self.sample(10)["phase"], "idle")
        self.assertEqual(self.status(10)["mode"], "manual")
        self.assertTrue(self.cmd("manual", "start", 10)["accepted"])
        self.assertEqual(self.sample(20)["phase"], "manual-running")


if __name__ == "__main__":
    unittest.main()
