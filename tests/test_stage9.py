import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from flow_monitor import classify, meter_observation
from irrigation import build_schedule
from models import IrrigationPolicy, PlotConfig, PolicyUpdate, PumpCommand, SimulatorConfig
from storage import Storage
from twin import build_twin


class MeterTests(unittest.TestCase):
    def test_calibrated_partial_window_and_resolution(self):
        plot = PlotConfig(irrigation_capacity_l_per_hour=600, flow_pulses_per_litre=60)
        observation = meter_observation(plot, {"seconds": 3, "pulses": 30}, 10)
        self.assertAlmostEqual(observation["metered_l"], 0.5)
        self.assertAlmostEqual(observation["expected_l"], 0.5)
        self.assertAlmostEqual(observation["observed_l_min"], 10)
        self.assertAlmostEqual(observation["window_l_min"], 3)
        self.assertEqual(classify(observation), ("normal", None))
        tiny = meter_observation(plot, {"seconds": 0.01, "pulses": 0}, 10)
        self.assertEqual(classify(tiny)[0], "insufficient-resolution")
        missing = meter_observation(plot, {"seconds": 5, "pulses": None, "meter_quality": "missing"}, 10)
        self.assertIsNone(missing["metered_l"])
        self.assertEqual(classify(missing), ("meter-unavailable", "critical"))


class FlowServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.storage = Storage(Path(self.temp.name) / "test.sqlite")
        self.storage.initialize()
        self.now = datetime(2026, 12, 22, 5, 30, tzinfo=timezone.utc)
        self.plot = PlotConfig(latitude=19, longitude=74, area_m2=10, irrigation_capacity_l_per_hour=3600,
                               flow_pulses_per_litre=100, water_available_l=500)
        self.storage.update_plot(self.plot)
        self.storage.update_irrigation_policy(PolicyUpdate(policy=IrrigationPolicy(
            max_runtime_seconds=120, min_rest_seconds=10, no_flow_timeout_seconds=20)))
        self.settings = SimulatorConfig(profile="dry", connectivity="offline")
        self.storage.update_simulator(self.settings)
        self.storage.sample_mock(self.now)

    def at(self, seconds):
        return self.now + timedelta(seconds=seconds)

    def cmd(self, identifier, action, seconds=0):
        stamp = self.at(seconds)
        return self.storage.pump_command(PumpCommand(command_id=identifier, action=action, issued_at=stamp,
            expires_at=stamp+timedelta(seconds=60)), stamp)

    def fault(self, hydraulic="none", meter="none"):
        self.storage.update_simulator(self.settings.model_copy(update={"flow_fault": hydraulic, "flow_meter_fault": meter}))

    def tick(self, seconds):
        self.storage.sample_mock(self.at(seconds))
        return self.storage.get_flow_status(now=self.at(seconds))

    def status(self, seconds=0):
        return self.storage.get_irrigation_status(self.at(seconds))

    def twin(self, seconds):
        plot, history, hourly = self.storage.get_twin_inputs(self.at(seconds))
        return build_twin(plot, history[0], {"location": None, "providers": []}, self.at(seconds), history=history, hourly=hourly)

    def alerts(self):
        return [event["details"]["code"] for sample in self.storage.get_samples(100)
                for event in sample["events"] if event["event_type"] == "alert"]

    def test_normal_partial_delivery_and_run_reconciliation(self):
        self.storage.update_plot_fields({"water_available_l": 5})
        self.tick(0)
        self.assertTrue(self.cmd("normal", "start")["accepted"])
        report = self.tick(10)
        self.assertEqual(report["latest"]["commanded_seconds"], 5)
        self.assertEqual(report["latest"]["observed_l_min"], 60)
        self.assertEqual(report["latest"]["window_l_min"], 30)
        self.assertEqual(report["latest"]["decision"], "normal")
        self.assertEqual(report["incidents"], [])
        self.assertEqual(report["today"]["metered_l"], 5)
        self.assertEqual(report["today"]["estimated_applied_l"], 5)
        self.assertEqual(report["today"]["potential_loss_l"], 0)
        self.assertEqual(report["today"]["budget_used_l"], 5)
        self.assertEqual(report["runs"][0]["reconciliation_residual_l"], 0)
        self.assertEqual(report["runs"][0]["expected_variance_l"], 0)
        self.assertEqual(self.status(10)["phase"], "idle")

    def test_startup_transient_and_persistent_low_flow_recovery(self):
        self.fault("startup-transient")
        self.assertTrue(self.cmd("startup", "start")["accepted"])
        first = self.tick(10)
        self.assertEqual(first["latest"]["truth_label"], "startup-transient")
        self.assertEqual(first["latest"]["decision"], "startup-grace")
        self.assertEqual(self.tick(20)["latest"]["observed_condition"], "normal")
        self.assertEqual(first["incidents"], [])
        self.fault("low-flow")
        self.assertEqual(self.tick(30)["latest"]["decision"], "persistence-pending")
        confirmed = self.tick(40)
        self.assertEqual(confirmed["latest"]["confirmed_condition"], "low-flow")
        incident_id = confirmed["active_incident_id"]
        self.assertEqual(self.tick(50)["active_incident_id"], incident_id)
        self.assertEqual(self.status(50)["phase"], "manual-running")
        self.fault()
        self.assertEqual(self.tick(60)["latest"]["decision"], "recovery-pending")
        recovered = self.tick(70)
        self.assertIsNone(recovered["active_incident_id"])
        self.assertEqual(len(recovered["incidents"]), 1)
        self.assertEqual(recovered["incidents"][0]["resolution"], "normal-flow-observed")
        self.assertEqual(recovered["incidents"][0]["onset_at"], self.at(30).isoformat())
        self.assertEqual(recovered["incidents"][0]["opened_at"], self.at(40).isoformat())
        self.assertEqual(self.alerts().count("flow-anomaly-opened"), 1)
        self.assertEqual(self.alerts().count("flow-anomaly-closed"), 1)
        self.assertTrue(self.cmd("stop", "stop", 70)["accepted"])
        report = self.storage.get_flow_status(now=self.at(70))
        self.assertEqual(report["runs"][0]["reconciliation_residual_l"], 0)
        self.assertLess(report["runs"][0]["expected_variance_l"], 0)

    def test_persistent_moderate_high_flow_and_severe_trip(self):
        self.fault("moderate-high-flow")
        self.assertTrue(self.cmd("high", "start")["accepted"])
        self.assertEqual(self.tick(10)["latest"]["decision"], "startup-grace")
        self.assertEqual(self.tick(20)["latest"]["decision"], "persistence-pending")
        report = self.tick(30)
        self.assertEqual(report["incidents"][0]["kind"], "high-flow")
        self.assertEqual(report["incidents"][0]["severity"], "warning")
        self.assertEqual(self.status(30)["phase"], "manual-running")
        self.fault("high-flow")
        report = self.tick(40)
        self.assertEqual(report["incidents"][0]["severity"], "critical")
        self.assertEqual(report["incidents"][0]["action"], "pump-stopped")
        self.assertEqual(self.status(40)["fault"], "high-flow")
        self.assertAlmostEqual(report["today"]["commanded_l"], 56.5, places=5)
        self.assertAlmostEqual(report["today"]["estimated_applied_l"], 40, places=5)
        self.assertAlmostEqual(report["today"]["suspected_excess_l"], 16.5, places=5)
        self.assertEqual(len(report["incidents"]), 1)
        self.assertEqual(self.alerts().count("flow-anomaly-opened"), 1)
        self.assertEqual(self.alerts().count("flow-anomaly-escalated"), 1)
        self.assertEqual(report["runs"][0]["reconciliation_residual_l"], 0)
        twin = self.twin(40)
        self.assertAlmostEqual(twin["root_state"]["metered_irrigation_l"], 56.5, places=3)
        self.assertAlmostEqual(twin["root_state"]["estimated_applied_irrigation_l"], 40, places=3)
        self.assertEqual(twin["root_state"]["mass_balance_residual_mm"], 0)

    def test_uncommanded_flow_consumes_budget_and_requires_recovery(self):
        self.fault("unexpected-flow")
        first = self.tick(10)
        self.assertEqual(first["latest"]["observed_condition"], "unexpected-flow")
        self.assertEqual(first["latest"]["decision"], "persistence-pending")
        self.assertFalse(self.cmd("blocked", "start", 10)["accepted"])
        report = self.tick(20)
        self.assertEqual(report["incidents"][0]["kind"], "unexpected-flow")
        self.assertEqual(report["incidents"][0]["action"], "controller-locked")
        self.assertEqual(self.storage.get_flow_health()["kind"], "unexpected-flow")
        self.assertEqual(self.status(20)["fault"], "unexpected-flow")
        self.assertEqual(report["today"]["metered_l"], 5)
        self.assertEqual(report["today"]["uncommanded_l"], 5)
        self.assertEqual(report["today"]["potential_loss_l"], 5)
        self.assertEqual(report["today"]["estimated_applied_l"], 0)
        self.assertEqual(report["today"]["budget_used_l"], 5)
        self.assertEqual(self.twin(20)["root_state"]["metered_irrigation_l"], 0)
        self.assertFalse(self.cmd("reset-early", "reset-fault", 20)["accepted"])
        self.fault()
        self.tick(30)
        self.assertFalse(self.cmd("reset-too-soon", "reset-fault", 30)["accepted"])
        report = self.tick(40)
        self.assertIsNone(report["active_incident_id"])
        self.assertIsNone(self.storage.get_flow_health()["kind"])
        self.assertEqual(self.status(40)["phase"], "fault-locked")
        self.assertTrue(self.cmd("reset", "reset-fault", 40)["accepted"])
        self.assertEqual(self.status(40)["phase"], "idle")
        self.assertEqual(report["lifetime"]["uncommanded_l"], 5)
        self.assertEqual(len(report["incidents"]), 1)

    def test_missing_meter_stops_and_does_not_invent_water_measurement(self):
        self.assertTrue(self.cmd("manual", "start")["accepted"])
        self.fault(meter="missing")
        report = self.tick(10)
        self.assertEqual(report["latest"]["meter_quality"], "missing")
        self.assertIsNone(report["latest"]["metered_l"])
        self.assertEqual(report["today"]["unknown_windows"], 1)
        self.assertEqual(report["today"]["unmetered_pump_seconds"], 10)
        self.assertEqual(report["today"]["metered_l"], 0)
        self.assertEqual(report["incidents"][0]["kind"], "meter-unavailable")
        self.assertEqual(self.status(10)["fault"], "meter-unavailable")
        self.assertEqual(self.twin(10)["root_state"]["estimated_applied_irrigation_l"], 0)
        self.assertEqual(report["runs"][0]["unknown_windows"], 1)
        self.assertFalse(self.cmd("reset-failed", "reset-fault", 10)["accepted"])
        self.fault()
        self.tick(20)
        recovered = self.tick(30)
        self.assertIsNone(recovered["active_incident_id"])
        self.assertTrue(self.cmd("reset", "reset-fault", 30)["accepted"])

    def test_no_flow_vs_stuck_meter_ground_truth_and_evaluation(self):
        self.fault(meter="stuck")
        self.assertTrue(self.cmd("manual", "start")["accepted"])
        self.tick(10)
        report = self.tick(20)
        self.assertEqual(self.status(20)["fault"], "no-flow")
        self.assertEqual(report["incidents"][0]["kind"], "no-flow")
        self.assertEqual(report["latest"]["truth_label"], "meter-stuck")
        self.assertEqual(report["latest"]["confirmed_condition"], "no-flow")
        self.assertEqual(report["today"]["expected_l"], 20)
        self.assertEqual(report["today"]["metered_l"], 0)
        self.assertTrue(any(row["truth_label"] == "meter-stuck" and row["confirmed_condition"] == "no-flow"
                            for row in report["evaluation"]["outcomes"]))
        self.assertFalse(self.cmd("reset-stuck", "reset-fault", 20)["accepted"])
        # Inject a real hydraulic no-flow condition in a second run.
        self.fault()
        self.assertTrue(self.cmd("reset", "reset-fault", 20)["accepted"])
        self.tick(30)
        self.cmd("manual-2", "start", 30)
        self.fault("no-flow")
        self.tick(40)
        report = self.tick(50)
        self.assertEqual(report["latest"]["truth_label"], "no-flow")
        self.assertEqual(report["latest"]["confirmed_condition"], "no-flow")
        self.assertTrue(any(row["truth_label"] == "no-flow" and row["confirmed_condition"] == "no-flow"
                            for row in report["evaluation"]["outcomes"]))

    def test_noisy_meter_is_measured_as_anomaly_ground_truth_separate(self):
        self.fault(meter="noisy")
        self.assertTrue(self.cmd("manual", "start")["accepted"])
        self.tick(10)
        report = self.tick(20)
        self.assertEqual(report["latest"]["truth_label"], "meter-noisy")
        self.assertEqual(report["latest"]["confirmed_condition"], "high-flow")
        self.assertEqual(self.status(20)["fault"], "high-flow")
        self.assertEqual(report["incidents"][0]["severity"], "critical")

    def test_restart_preserves_incidents_water_totals_and_sample_provenance(self):
        self.fault("unexpected-flow")
        self.tick(10)
        report = self.tick(20)
        incident_id = report["active_incident_id"]
        reopened = Storage(self.storage.path)
        reopened.initialize()
        stored = reopened.get_flow_status(now=self.at(20))
        self.assertEqual(stored["active_incident_id"], incident_id)
        self.assertEqual(stored["today"]["metered_l"], 5)
        self.assertEqual(stored["lifetime"]["metered_l"], 5)
        self.assertEqual(len(stored["incidents"]), 1)
        self.assertIn("flow", reopened.get_samples(1)[0])
        self.assertEqual(reopened.get_samples(1)[0]["flow"]["pulses"], 250)
        self.assertNotIn("truth_label", reopened.get_samples(1)[0]["flow"])

    def test_automatic_target_and_meter_ledger_reconcile(self):
        self.storage.update_plot_fields({"water_available_l": 20})
        self.storage.update_irrigation_policy(PolicyUpdate(policy=IrrigationPolicy(max_runtime_seconds=10, min_rest_seconds=10)), self.now)
        self.tick(0)
        policy, state, run_id, _ = self.storage.get_schedule_context()
        plot = self.storage.get_plot()
        plan = build_schedule(plot, self.twin(0), policy, state, self.now)
        plan["automatic_eligible"] = True
        stored = self.storage.save_schedule(plan, state["revision"], run_id, self.now)
        self.assertTrue(stored["recommended"]["actions"])
        self.tick(10)
        report = self.tick(20)
        run = report["runs"][0]
        self.assertEqual(run["target_l"], 10)
        self.assertEqual(run["metered_l"], 10)
        self.assertEqual(run["expected_l"], 10)
        self.assertEqual(run["target_variance_l"], 0)
        self.assertEqual(run["reconciliation_residual_l"], 0)

    def test_daily_accounting_carries_history_without_double_count(self):
        self.fault("unexpected-flow")
        self.tick(10)
        self.tick(20)
        self.fault()
        report = self.tick(86400)
        self.assertEqual(report["today"]["metered_l"], 0)
        self.assertEqual(report["today"]["budget_used_l"], 0)
        self.assertEqual(report["lifetime"]["metered_l"], 5)
        self.assertEqual(len(report["days"]), 2)
        self.assertEqual(report["days"][1]["metered_l"], 5)


if __name__ == "__main__":
    unittest.main()
