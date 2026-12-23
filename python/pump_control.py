"""Persistent mock pump state transitions and interval safety enforcement."""
import math
from datetime import timedelta

from irrigation import allowed_run_seconds
from simulator import SAMPLE_INTERVAL_SECONDS
from flow_monitor import pulse_volume, meter_observation
from twin_et import IST
from weather import parse_time


def new_state(now):
    return {"revision": 0, "active_run": None, "fault": None, "last_stop_at": None,
            "last_reason": "initialized", "budget_day": now.astimezone(IST).date().isoformat(),
            "used_l": 0.0, "plan_id": None}


def phase(state):
    if state["fault"]:
        return "fault-locked"
    run = state["active_run"]
    return f"{run['mode']}-running" if run else "idle"


def invalidate_plan(state):
    state["revision"] += 1
    state["plan_id"] = None


def stop(state, now, reason, *, fault=False):
    run = state["active_run"]
    if run:
        run = {**run, "ended_at": now.isoformat(), "stop_reason": reason}
    state["active_run"] = None
    state["last_stop_at"] = now.isoformat()
    state["last_reason"] = reason
    if fault:
        state["fault"] = reason
    invalidate_plan(state)
    return run


def roll_day(state, now):
    day = now.astimezone(IST).date().isoformat()
    if day == state["budget_day"]:
        return None
    run = stop(state, now, "daily-allowance-boundary") if state["active_run"] else None
    state["budget_day"] = day
    state["used_l"] = 0.0
    invalidate_plan(state)
    return run


def start_error(state, policy, plot, settings, now, fresh, *, automatic=False):
    if state["fault"]:
        return "fault-locked"
    if not settings.enabled or not fresh:
        return "simulator-paused-or-samples-stale"
    if automatic and policy.mode != "automatic":
        return "manual-mode"
    if not automatic and policy.profile == "commercial" and policy.mode != "manual":
        return "commercial-automatic-mode"
    if plot.irrigation_capacity_l_per_hour <= 0:
        return "pump-capacity-unavailable"
    if plot.water_available_l - state["used_l"] < 1 / plot.flow_pulses_per_litre:
        return "water-allowance-exhausted"
    if allowed_run_seconds(now, policy) < 1:
        return "outside-operating-window"
    last = state["last_stop_at"]
    if not state["active_run"] and last and now < parse_time(last) + timedelta(seconds=policy.min_rest_seconds):
        return "minimum-rest-time"
    return None


def begin(state, now, command_id, mode, target_l=None, plan_id=None, max_seconds=None):
    state["active_run"] = {"id": command_id, "mode": mode, "started_at": now.isoformat(),
                           "last_tick_at": now.isoformat(), "runtime_seconds": 0.0, "delivered_l": 0.0,
                           "zero_flow_seconds": 0.0, "target_l": target_l, "plan_id": plan_id,
                           "planned_target_l": target_l, "max_seconds": max_seconds, "initial_mode": mode}
    state["last_reason"] = f"{mode}-start"
    invalidate_plan(state)


def command(state, policy, plot, settings, request, now, fresh, *, flow_start_ready=True, flow_reset_ready=True):
    """Return accepted/rejected acknowledgement and any completed run."""
    if request.expires_at <= now or request.issued_at > now + timedelta(seconds=5):
        return False, "expired-or-future-command", None
    ttl = (request.expires_at - request.issued_at).total_seconds()
    if not 0 < ttl <= 120:
        return False, "invalid-command-lifetime", None
    action = request.action
    if action == "emergency-stop":
        run = stop(state, now, "emergency-stop", fault=True)
        return True, "emergency-stop", run
    if action == "stop":
        run = stop(state, now, "manual-stop")
        return True, "manual-stop", run
    if action == "reset-fault":
        if not state["fault"]:
            return False, "no-fault-to-reset", None
        if not flow_reset_ready:
            return False, "flow-recovery-not-confirmed", None
        if state["fault"] in ("no-flow", "high-flow") and settings.flow_fault in ("no-flow", "high-flow"):
            return False, "clear-flow-fault-first", None
        if state["fault"] in ("no-flow", "high-flow", "meter-unavailable") and settings.flow_meter_fault != "none":
            return False, "clear-meter-fault-first", None
        if state["fault"] == "unexpected-flow" and settings.flow_fault == "unexpected-flow":
            return False, "clear-flow-fault-first", None
        state["fault"] = None
        stop(state, now, "fault-reset")
        return True, "fault-reset", None
    if not flow_start_ready:
        return False, "flow-meter-or-off-flow-not-ready", None
    rejected = start_error(state, policy, plot, settings, now, fresh)
    if rejected:
        return False, rejected, None
    active = state["active_run"]
    if active:
        if active["mode"] == "manual":
            return False, "already-running", None
        # Low-connectivity override retains the original runtime and metered water.
        active["mode"] = "manual"
        active["target_l"] = None
        active["max_seconds"] = None
        state["last_reason"] = "manual-override"
        invalidate_plan(state)
        return True, "manual-override", None
    begin(state, now, request.command_id, "manual")
    return True, "manual-start", None


def auto_start(state, policy, plot, settings, now, fresh, plan):
    if state["active_run"] or not plan or plan["status"] != "ready" or not plan.get("recommended"):
        return None
    if parse_time(plan["expires_at"]) <= now or not plan.get("automatic_eligible"):
        return None
    if start_error(state, policy, plot, settings, now, fresh, automatic=True):
        return None
    actions = plan["recommended"]["actions"]
    if not actions:
        return None
    first = actions[0]
    due = parse_time(first["start_at"])
    if due > now or now - due > timedelta(seconds=60):
        return None
    # A delayed controller tick must still fit the approved duration and current budget.
    duration = first["duration_seconds"]
    target = first["target_l"]
    if not 1 <= duration <= policy.max_runtime_seconds or duration > allowed_run_seconds(now, policy):
        return None
    if target > plot.water_available_l - state["used_l"] + 1e-6 or target <= 0:
        return None
    if target > plot.irrigation_capacity_l_per_hour * duration / 3600 + 1e-6:
        return None
    run_id = f"auto-{plan['id']}"
    begin(state, now, run_id, "auto", target_l=target, plan_id=plan["id"], max_seconds=duration)
    return run_id


def meter_multiplier(settings, step):
    return {"none": 1, "missing": 0, "stuck": 0, "noisy": 1.8 if step % 2 == 0 else 0.4}[settings.flow_meter_fault]


def mock_frame(plot, settings, step, *, seconds=0.0, true_pulses=0, measured_pulses=0, run=None,
               elapsed_before=0.0, hydraulic_truth="normal"):
    quality = "missing" if settings.flow_meter_fault == "missing" else "valid"
    if quality == "missing":
        measured_pulses = None
    label = hydraulic_truth
    if settings.flow_meter_fault == "missing" or (settings.flow_meter_fault != "none" and (seconds > 0 or true_pulses)):
        label = "meter-" + settings.flow_meter_fault
    true_volume = pulse_volume(true_pulses, plot.flow_pulses_per_litre)
    true_applied = true_volume if seconds > 0 else 0.0
    if hydraulic_truth == "high-flow":
        true_applied = min(true_applied, plot.irrigation_capacity_l_per_hour * seconds / 3600)
    return {"seconds": seconds, "pulses": measured_pulses, "meter_quality": quality,
            "pump_run_id": run["id"] if run else None, "run_elapsed_before_s": elapsed_before,
            "true_pulses": true_pulses, "truth_applied_l": true_applied,
            "truth_label": label, "hydraulic_truth": hydraulic_truth, "meter_fault": settings.flow_meter_fault}


def interval(state, policy, plot, settings, now, step=0):
    """Advance actual mock flow for the elapsed sampling interval.

    The simulator can stop exactly on a metered pulse at the configured volume
    limit. This emulates continuous pulse feedback for the future MCU controller.
    """
    run = state["active_run"]
    nominal = plot.irrigation_capacity_l_per_hour / 3600
    if not run:
        pulses = math.floor(nominal * SAMPLE_INTERVAL_SECONDS * plot.flow_pulses_per_litre * 0.25) if settings.flow_fault == "unexpected-flow" else 0
        measured = math.floor(pulses * meter_multiplier(settings, step))
        frame = mock_frame(plot, settings, step, true_pulses=pulses, measured_pulses=measured,
                           hydraulic_truth="unexpected-flow" if settings.flow_fault == "unexpected-flow" and nominal > 0 else "normal")
        # Off-flow is metered expenditure too, although it is never credited to the crop.
        state["used_l"] += pulse_volume(frame["pulses"], plot.flow_pulses_per_litre) or 0.0
        return frame, None
    last = parse_time(run["last_tick_at"])
    elapsed = (now - last).total_seconds()
    age = (now - parse_time(run["started_at"])).total_seconds()
    if elapsed < 0 or elapsed > SAMPLE_INTERVAL_SECONDS * 2.5 or age < 0:
        return mock_frame(plot, settings, step), stop(state, now, "sampling-interrupted", fault=True)
    if not settings.enabled or nominal <= 0:
        return mock_frame(plot, settings, step), stop(state, now, "simulator-or-capacity-unavailable", fault=True)
    max_runtime = min(policy.max_runtime_seconds, run["max_seconds"] or policy.max_runtime_seconds)
    remaining_time = max(0, max_runtime - max(run["runtime_seconds"], age - max(0, elapsed)))
    available_window = allowed_run_seconds(last, policy)
    seconds = min(max(0, elapsed), SAMPLE_INTERVAL_SECONDS, remaining_time, available_window)
    budget = max(0, plot.water_available_l - state["used_l"])
    remaining_target = max(0, run["target_l"] - run["delivered_l"]) if run["target_l"] is not None else math.inf
    allowed_pulses = math.floor(min(budget, remaining_target) * plot.flow_pulses_per_litre + 1e-7)
    elapsed_before = run["runtime_seconds"]
    factors = {"none": 1, "startup-transient": 0.35 if elapsed_before < 10 else 1,
               "low-flow": 0.35, "no-flow": 0, "moderate-high-flow": 1.35, "high-flow": 1.6, "unexpected-flow": 1}
    actual = nominal * factors[settings.flow_fault]
    if allowed_pulses <= 0 or seconds <= 0:
        if elapsed == 0 and allowed_pulses > 0:
            return mock_frame(plot, settings, step), None
        reason = "target-reached" if remaining_target < 1 / plot.flow_pulses_per_litre else "water-allowance-exhausted" if budget < 1 / plot.flow_pulses_per_litre else "operating-window-ended" if available_window <= 0 else "maximum-runtime"
        return mock_frame(plot, settings, step), stop(state, now, reason, fault=reason == "maximum-runtime")
    measured_rate = actual * meter_multiplier(settings, step)
    limiting_rate = max(actual, measured_rate)
    if limiting_rate > 0:
        seconds = min(seconds, allowed_pulses / (limiting_rate * plot.flow_pulses_per_litre))
    # Carry fractional pulses across samples so small-capacity pumps do not
    # repeatedly lose less-than-one-pulse flow through integer rounding.
    carry = run.get("pulse_fraction", 0.0)
    raw = carry + measured_rate * seconds * plot.flow_pulses_per_litre
    pulses = min(allowed_pulses, math.floor(raw + 1e-7))
    run["pulse_fraction"] = max(0, raw - pulses)
    true_raw = run.get("true_pulse_fraction", 0.0) + actual * seconds * plot.flow_pulses_per_litre
    true_pulses = min(allowed_pulses, math.floor(true_raw + 1e-7))
    run["true_pulse_fraction"] = max(0, true_raw - true_pulses)
    hydraulic_truth = settings.flow_fault if settings.flow_fault in ("low-flow", "no-flow", "high-flow") else (
        "high-flow" if settings.flow_fault == "moderate-high-flow" else
        "startup-transient" if settings.flow_fault == "startup-transient" and elapsed_before < 10 else "normal")
    frame = mock_frame(plot, settings, step, seconds=seconds, true_pulses=true_pulses, measured_pulses=pulses,
                       run=run, elapsed_before=elapsed_before, hydraulic_truth=hydraulic_truth)
    measurement = meter_observation(plot, frame, SAMPLE_INTERVAL_SECONDS)
    delivered = measurement["metered_l"] or 0.0
    run["runtime_seconds"] += seconds
    run["delivered_l"] += delivered
    run["last_tick_at"] = now.isoformat()
    run["zero_flow_seconds"] = run["zero_flow_seconds"] + seconds if frame["pulses"] == 0 else 0.0
    run["expected_l"] = run.get("expected_l", 0.0) + measurement["expected_l"]
    run["estimated_applied_l"] = run.get("estimated_applied_l", 0.0) + (measurement["estimated_applied_l"] or 0.0)
    if measurement["metered_l"] is None:
        run["unmetered_seconds"] = run.get("unmetered_seconds", 0.0) + seconds
    state["used_l"] += delivered
    finished = None
    remaining_target = run["target_l"] - run["delivered_l"] if run["target_l"] is not None else math.inf
    measured_rate = delivered / seconds if seconds > 0 else 0
    if measurement["meter_quality"] != "valid":
        finished = stop(state, now, "meter-unavailable", fault=True)
    elif seconds > 0 and measured_rate > nominal * 1.5:
        finished = stop(state, now, "high-flow", fault=True)
    elif run["zero_flow_seconds"] >= policy.no_flow_timeout_seconds:
        finished = stop(state, now, "no-flow", fault=True)
    elif remaining_target < 1 / plot.flow_pulses_per_litre:
        finished = stop(state, now, "target-reached")
    elif plot.water_available_l - state["used_l"] < 1 / plot.flow_pulses_per_litre:
        finished = stop(state, now, "water-allowance-exhausted")
    elif run["runtime_seconds"] >= max_runtime - 1e-6 or age >= max_runtime:
        reason = "maximum-runtime" if run["mode"] == "manual" or run["max_seconds"] is None or max_runtime >= policy.max_runtime_seconds else "scheduled-duration-completed"
        finished = stop(state, now, reason, fault=reason == "maximum-runtime")
    elif allowed_run_seconds(now, policy) < 1:
        finished = stop(state, now, "operating-window-ended")
    return frame, finished
