"""Independent, evidence-based flow monitoring and volume estimates.

The detector receives measured pulse observations, commanded pump duration and
nominal capacity. Simulator ground truth is stored separately for evaluation.
"""
from weather import parse_time


MONITOR_VERSION = 1
STARTUP_GRACE_SECONDS = 10
CONFIRM_WINDOWS = 2
RECOVERY_WINDOWS = 2
LOW_RATIO = 0.75
HIGH_RATIO = 1.25
SEVERE_HIGH_RATIO = 1.5
MIN_EXPECTED_PULSES = 3

DESCRIPTIONS = {
    "low-flow": "Suspected restriction, blockage, pump degradation or meter error.",
    "no-flow": "Suspected dry run, blockage, stopped pump or missing meter signal.",
    "high-flow": "Suspected leak, open line, abnormal pressure or meter error.",
    "unexpected-flow": "Measured flow with no commanded irrigation; possible leak, valve or meter fault.",
    "meter-unavailable": "Meter pulse measurement missing or invalid; delivered water cannot be verified.",
}


def pulse_volume(pulses, pulses_per_litre):
    return pulses / pulses_per_litre if pulses is not None else None


def meter_observation(plot, control, interval_seconds):
    """Convert one calibrated pulse window, including partial actuator intervals."""
    seconds = control["seconds"]
    nominal = plot.irrigation_capacity_l_per_hour / 60
    pulses = control["pulses"]
    quality = control.get("meter_quality", "valid")
    if pulses is None or type(pulses) is not int or pulses < 0 or quality != "valid":
        pulses = None
        quality = "missing" if quality == "missing" else "invalid"
    metered = pulse_volume(pulses, plot.flow_pulses_per_litre)
    expected = nominal * seconds / 60
    commanded = seconds > 0
    elapsed = seconds if commanded else interval_seconds
    rate = None if metered is None else metered * 60 / elapsed
    average = None if metered is None else metered * 60 / interval_seconds
    expected_rate = nominal if commanded else 0.0
    ratio = rate / nominal if commanded and rate is not None and nominal > 0 else None
    # High upstream flow is not evidence that the entire surplus reached roots.
    # Credit nominal volume at most during high flow, and disclose the unverified excess.
    excess = max(0.0, metered - expected) if metered is not None and commanded and ratio is not None and ratio > HIGH_RATIO else 0.0
    applied = (metered - excess) if metered is not None and commanded else (0.0 if not commanded else None)
    return {"version": MONITOR_VERSION, "window_seconds": interval_seconds, "commanded_seconds": seconds,
            "pump_on": commanded, "pump_run_id": control.get("pump_run_id"),
            "run_elapsed_before_s": control.get("run_elapsed_before_s", 0),
            "meter_quality": quality, "pulses": pulses, "pulses_per_litre": plot.flow_pulses_per_litre,
            "nominal_l_min": nominal, "expected_l_min": expected_rate, "observed_l_min": rate,
            "window_l_min": average, "expected_l": expected, "metered_l": metered,
            "commanded_l": metered if commanded else 0.0, "uncommanded_l": metered if not commanded else 0.0,
            "estimated_applied_l": applied, "suspected_excess_l": excess if metered is not None else None,
            "ratio": ratio}


def classify(window):
    """Classify observations without access to the simulator fault settings."""
    if window["meter_quality"] != "valid":
        return "meter-unavailable", "critical"
    if window["pump_on"]:
        expected_pulses = window["expected_l"] * window["pulses_per_litre"]
        if expected_pulses < MIN_EXPECTED_PULSES:
            return "insufficient-resolution", None
        if window["pulses"] == 0:
            return "no-flow", "critical"
        ratio = window["ratio"]
        if ratio is not None and ratio > HIGH_RATIO:
            return "high-flow", "critical" if ratio > SEVERE_HIGH_RATIO else "warning"
        if ratio is not None and ratio < LOW_RATIO:
            return "low-flow", "warning"
    else:
        # Reject pulse-count quantization and very small residual flows.
        threshold = max(2 / window["pulses_per_litre"], window["nominal_l_min"] * window["window_seconds"] / 60 * 0.05)
        if window["metered_l"] > threshold:
            return "unexpected-flow", "critical"
    return "normal", None


def new_monitor():
    return {"candidate": None, "candidate_windows": 0, "candidate_seconds": 0.0, "candidate_since": None, "candidate_run": None,
            "active_id": None, "active_kind": None, "active_severity": None,
            "recovery_windows": 0, "last_at": None, "last_run_id": None}


def assess(state, window, now, simulation_run_id, *, local_stop=None, no_flow_timeout=30):
    """Advance persistence/recovery counters and return actions for the storage layer."""
    previous_at = state.get("last_at")
    continuous = previous_at is not None and 0 <= (now - parse_time(previous_at)).total_seconds() <= 2.5 * window["window_seconds"]
    run_changed = state["last_run_id"] is not None and state["last_run_id"] != simulation_run_id
    if not continuous or run_changed:
        state.update(candidate=None, candidate_windows=0, candidate_seconds=0.0, candidate_run=None, candidate_since=None, recovery_windows=0)
    state["last_at"] = now.isoformat()
    state["last_run_id"] = simulation_run_id

    condition, severity = classify(window)
    # A controller safety trip is independent measured evidence even if it precedes
    # the advisory detector's startup grace and persistence threshold.
    forced = local_stop in ("no-flow", "high-flow", "meter-unavailable")
    if forced:
        condition, severity = local_stop, "critical"
    startup = window["pump_on"] and window["run_elapsed_before_s"] < STARTUP_GRACE_SECONDS
    result = {"observed_condition": condition, "severity": severity, "confirmed_condition": None,
              "startup_grace": startup, "candidate_windows": 0, "open": False, "resolve": None,
              "protective_stop": False, "decision": "normal"}
    active = state["active_kind"]
    if run_changed and active:
        result["resolve"] = "simulation-run-changed"
        active = None
    if condition == "normal":
        state.update(candidate=None, candidate_windows=0, candidate_seconds=0.0, candidate_run=None, candidate_since=None)
        if active:
            state["recovery_windows"] += 1
            if state["recovery_windows"] >= RECOVERY_WINDOWS:
                result["resolve"] = "normal-flow-observed" if window["pump_on"] or active in ("unexpected-flow", "meter-unavailable") else "flow-stopped-cause-unverified"
                result["decision"] = "recovered"
            else:
                result["decision"] = "recovery-pending"
        return result
    state["recovery_windows"] = 0
    if condition == "insufficient-resolution":
        state.update(candidate=None, candidate_windows=0, candidate_seconds=0.0, candidate_run=None, candidate_since=None)
        result["decision"] = "insufficient-resolution"
        return result
    immediate = forced or (condition == "high-flow" and severity == "critical") or (condition == "meter-unavailable" and window["pump_on"])
    if startup and not immediate:
        state.update(candidate=None, candidate_windows=0, candidate_seconds=0.0, candidate_run=None, candidate_since=None)
        result["decision"] = "startup-grace"
        return result
    key = window["pump_run_id"] if window["pump_on"] else None
    duration = window["commanded_seconds"] if window["pump_on"] else window["window_seconds"]
    if state["candidate"] != condition or state["candidate_run"] != key:
        state.update(candidate=condition, candidate_windows=1, candidate_seconds=duration, candidate_run=key, candidate_since=now.isoformat())
    else:
        state["candidate_windows"] += 1
        state["candidate_seconds"] = state.get("candidate_seconds", 0) + duration
    result["candidate_windows"] = state["candidate_windows"]
    result["candidate_seconds"] = state["candidate_seconds"]
    result["candidate_since"] = state["candidate_since"]
    threshold_seconds = no_flow_timeout if condition == "no-flow" else CONFIRM_WINDOWS * window["window_seconds"]
    confirmed = immediate or active == condition or (state["candidate_windows"] >= CONFIRM_WINDOWS and state["candidate_seconds"] >= threshold_seconds - 1e-6)
    if not confirmed:
        result["decision"] = "persistence-pending"
        return result
    result.update(confirmed_condition=condition, decision="confirmed", protective_stop=severity == "critical")
    if active != condition:
        if active:
            result["resolve"] = "condition-changed"
        result["open"] = True
    return result
