"""SQLite flow ledger, anomaly incidents and accounting summaries."""
import json

from flow_monitor import DESCRIPTIONS, MONITOR_VERSION, assess, meter_observation, new_monitor
from simulator import SAMPLE_INTERVAL_SECONDS
from twin_et import IST
from weather import parse_time


def initialize_schema(db):
    db.execute("""CREATE TABLE flow_monitor_state (
        plot_id INTEGER PRIMARY KEY REFERENCES plots(id), state TEXT NOT NULL
    )""")
    db.execute("""CREATE TABLE flow_incidents (
        id INTEGER PRIMARY KEY, plot_id INTEGER NOT NULL REFERENCES plots(id),
        simulation_run_id INTEGER REFERENCES simulation_runs(id), pump_run_id TEXT,
        kind TEXT NOT NULL, severity TEXT NOT NULL, onset_at TEXT NOT NULL, opened_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL, closed_at TEXT, resolution TEXT,
        occurrences INTEGER NOT NULL, first_sample_id INTEGER NOT NULL REFERENCES samples(id),
        last_sample_id INTEGER NOT NULL REFERENCES samples(id), evidence TEXT NOT NULL,
        action TEXT NOT NULL, notification_status TEXT NOT NULL
    )""")
    db.execute("""CREATE TABLE flow_windows (
        sample_id INTEGER PRIMARY KEY REFERENCES samples(id) ON DELETE CASCADE,
        plot_id INTEGER NOT NULL REFERENCES plots(id), simulation_run_id INTEGER REFERENCES simulation_runs(id),
        pump_run_id TEXT, observed_at TEXT NOT NULL, account_day TEXT NOT NULL,
        incident_id INTEGER REFERENCES flow_incidents(id), meter_quality TEXT NOT NULL,
        commanded_seconds REAL NOT NULL, expected_l REAL NOT NULL, metered_l REAL,
        commanded_l REAL, uncommanded_l REAL, applied_l REAL, excess_l REAL,
        truth_label TEXT NOT NULL, hydraulic_truth TEXT NOT NULL, meter_fault TEXT NOT NULL,
        observed_condition TEXT NOT NULL, confirmed_condition TEXT, decision TEXT NOT NULL,
        observation TEXT NOT NULL
    )""")
    db.execute("CREATE INDEX flow_windows_run ON flow_windows(pump_run_id)")
    db.execute("CREATE INDEX flow_windows_plot_time ON flow_windows(plot_id, observed_at)")
    db.execute("""CREATE TABLE flow_daily (
        plot_id INTEGER NOT NULL REFERENCES plots(id), day TEXT NOT NULL,
        windows INTEGER NOT NULL, valid_windows INTEGER NOT NULL, unknown_windows INTEGER NOT NULL,
        unmetered_pump_seconds REAL NOT NULL, metered_l REAL NOT NULL, commanded_l REAL NOT NULL,
        uncommanded_l REAL NOT NULL, estimated_applied_l REAL NOT NULL, suspected_excess_l REAL NOT NULL,
        expected_l REAL NOT NULL, PRIMARY KEY(plot_id, day)
    )""")
    db.execute("CREATE INDEX flow_incidents_plot_time ON flow_incidents(plot_id, opened_at)")


def ensure_monitor(db, plot_id):
    db.execute("INSERT OR IGNORE INTO flow_monitor_state VALUES (?, ?)", (plot_id, json.dumps(new_monitor())))


def monitor_state(db, plot_id):
    return json.loads(db.execute("SELECT state FROM flow_monitor_state WHERE plot_id = ?", (plot_id,)).fetchone()[0])


def event_details(code, incident_id, **details):
    return {"code": code, "incident_id": incident_id, **details}


def record_window(db, plot_id, simulation_run_id, sample_id, now, plot, policy, control, local_stop):
    """Persist one observation and advance incident state in the sample transaction."""
    window = meter_observation(plot, control, SAMPLE_INTERVAL_SECONDS)
    state = monitor_state(db, plot_id)
    result = assess(state, window, now, simulation_run_id, local_stop=local_stop,
                    no_flow_timeout=policy.no_flow_timeout_seconds)
    observed_at = now.isoformat()
    events = []
    if result["resolve"] and state["active_id"] is not None:
        active_id = state["active_id"]
        db.execute("UPDATE flow_incidents SET closed_at = ?, resolution = ? WHERE id = ? AND closed_at IS NULL",
                   (observed_at, result["resolve"], active_id))
        events.append(event_details("flow-anomaly-closed", active_id, kind=state["active_kind"], resolution=result["resolve"],
                                    delivery_status="local-recorded"))
        state.update(active_id=None, active_kind=None, active_severity=None, recovery_windows=0)

    evidence = {key: window[key] for key in (
        "pump_on", "commanded_seconds", "pulses", "pulses_per_litre", "meter_quality",
        "expected_l_min", "observed_l_min", "expected_l", "metered_l", "ratio")}
    evidence.update({"startup_grace": result["startup_grace"], "candidate_windows": result["candidate_windows"],
                     "candidate_seconds": result.get("candidate_seconds", 0),
                     "local_stop": local_stop})
    kind = result["confirmed_condition"]
    if kind:
        severity = result["severity"]
        if result["open"]:
            cursor = db.execute("""INSERT INTO flow_incidents(plot_id, simulation_run_id, pump_run_id, kind,
                severity, onset_at, opened_at, last_seen_at, occurrences, first_sample_id, last_sample_id,
                evidence, action, notification_status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)""",
                (plot_id, simulation_run_id, window["pump_run_id"], kind, severity, result.get("candidate_since", observed_at), observed_at, observed_at,
                 sample_id, sample_id, json.dumps(evidence, allow_nan=False), "advisory", "local-recorded"))
            state.update(active_id=cursor.lastrowid, active_kind=kind, active_severity=severity)
            events.append(event_details("flow-anomaly-opened", cursor.lastrowid, kind=kind, severity=severity,
                                        description=DESCRIPTIONS[kind], delivery_status="local-recorded"))
        elif state["active_id"] is not None:
            if severity == "critical" and state["active_severity"] != "critical":
                state["active_severity"] = "critical"
                events.append(event_details("flow-anomaly-escalated", state["active_id"], kind=kind, severity=severity,
                                            delivery_status="local-recorded"))
            db.execute("""UPDATE flow_incidents SET last_seen_at = ?, last_sample_id = ?, occurrences = occurrences + 1,
                severity = ?, evidence = ? WHERE id = ?""",
                (observed_at, sample_id, state["active_severity"], json.dumps(evidence, allow_nan=False), state["active_id"]))

    observation = {**window, "observed_at": observed_at, "sample_id": sample_id,
                   "simulation_run_id": simulation_run_id, "observed_condition": result["observed_condition"],
                   "confirmed_condition": kind, "severity": result["severity"], "decision": result["decision"],
                   "startup_grace": result["startup_grace"], "candidate_windows": result["candidate_windows"],
                   "candidate_seconds": result.get("candidate_seconds", 0),
                   "incident_id": state["active_id"], "estimated_applied_mm": None if window["estimated_applied_l"] is None else window["estimated_applied_l"] / plot.area_m2}
    day = now.astimezone(IST).date().isoformat()
    db.execute("""INSERT INTO flow_windows(sample_id, plot_id, simulation_run_id, pump_run_id, observed_at,
        account_day, incident_id, meter_quality, commanded_seconds, expected_l, metered_l,
        commanded_l, uncommanded_l, applied_l, excess_l, truth_label, hydraulic_truth, meter_fault,
        observed_condition, confirmed_condition, decision, observation)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (sample_id, plot_id, simulation_run_id, window["pump_run_id"], observed_at, day, state["active_id"],
         window["meter_quality"], window["commanded_seconds"], window["expected_l"], window["metered_l"],
         window["commanded_l"], window["uncommanded_l"], window["estimated_applied_l"], window["suspected_excess_l"],
         control["truth_label"], control["hydraulic_truth"], control["meter_fault"], result["observed_condition"],
         kind, result["decision"], json.dumps(observation, allow_nan=False)))
    valid = int(window["meter_quality"] == "valid")
    db.execute("""INSERT INTO flow_daily VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(plot_id, day) DO UPDATE SET
        windows = windows + 1, valid_windows = valid_windows + excluded.valid_windows,
        unknown_windows = unknown_windows + excluded.unknown_windows,
        unmetered_pump_seconds = unmetered_pump_seconds + excluded.unmetered_pump_seconds,
        metered_l = metered_l + excluded.metered_l, commanded_l = commanded_l + excluded.commanded_l,
        uncommanded_l = uncommanded_l + excluded.uncommanded_l,
        estimated_applied_l = estimated_applied_l + excluded.estimated_applied_l,
        suspected_excess_l = suspected_excess_l + excluded.suspected_excess_l, expected_l = expected_l + excluded.expected_l""",
        (plot_id, day, valid, 1 - valid, 0 if valid else window["commanded_seconds"],
         window["metered_l"] or 0, window["commanded_l"] or 0, window["uncommanded_l"] or 0,
         window["estimated_applied_l"] or 0, window["suspected_excess_l"] or 0, window["expected_l"]))
    db.execute("UPDATE flow_monitor_state SET state = ? WHERE plot_id = ?", (json.dumps(state, allow_nan=False), plot_id))
    return observation, events, result["protective_stop"]


def mark_protection(db, incident_id, action):
    if incident_id is not None:
        db.execute("UPDATE flow_incidents SET action = ? WHERE id = ? AND action = 'advisory'", (action, incident_id))


def reset_allowed(db, plot_id, fault):
    if fault not in ("unexpected-flow", "meter-unavailable"):
        return True
    state = monitor_state(db, plot_id)
    if state["active_kind"] in ("unexpected-flow", "meter-unavailable"):
        return False
    row = db.execute("SELECT meter_quality, observed_condition FROM flow_windows WHERE plot_id = ? ORDER BY sample_id DESC LIMIT 1",
                     (plot_id,)).fetchone()
    return row is not None and row["meter_quality"] == "valid" and row["observed_condition"] == "normal"


def current_start_allowed(db, plot_id):
    row = db.execute("SELECT meter_quality, observed_condition FROM flow_windows WHERE plot_id = ? ORDER BY sample_id DESC LIMIT 1",
                     (plot_id,)).fetchone()
    return row is None or (row["meter_quality"] == "valid" and row["observed_condition"] != "unexpected-flow")


TOTAL_FIELDS = ("windows", "valid_windows", "unknown_windows", "unmetered_pump_seconds", "metered_l",
                "commanded_l", "uncommanded_l", "estimated_applied_l", "suspected_excess_l", "expected_l")


def totals(row=None):
    result = {key: round(row[key] or 0, 6) if row is not None else 0 for key in TOTAL_FIELDS}
    result["potential_loss_l"] = round(result["uncommanded_l"] + result["suspected_excess_l"], 6)
    return result


def daily_history(db, plot_id, limit):
    return [{"day": row["day"], **totals(row)} for row in db.execute(
        "SELECT * FROM flow_daily WHERE plot_id = ? ORDER BY day DESC LIMIT ?", (plot_id, limit))]


def run_reconciliation(db, run):
    row = db.execute("""SELECT COUNT(*) AS windows, SUM(metered_l) AS metered_l, SUM(expected_l) AS expected_l,
        SUM(applied_l) AS applied_l, SUM(excess_l) AS excess_l,
        SUM(CASE WHEN meter_quality != 'valid' THEN commanded_seconds ELSE 0 END) AS unmetered_pump_seconds,
        SUM(CASE WHEN meter_quality != 'valid' THEN 1 ELSE 0 END) AS unknown_windows
        FROM flow_windows WHERE pump_run_id = ?""", (run["id"],)).fetchone()
    delivered = run["delivered_l"]
    target = run.get("planned_target_l", run.get("target_l"))
    expected = row["expected_l"]
    coverage = "monitored" if row["windows"] else "legacy-controller-only" if run.get("ended_at") else "awaiting-flow"
    return {"id": run["id"], "mode": run["mode"], "started_at": run["started_at"], "ended_at": run.get("ended_at"),
            "stop_reason": run.get("stop_reason"), "target_l": target, "metered_l": round(delivered, 6),
            "expected_l": None if expected is None else round(expected, 6),
            "estimated_applied_l": None if row["applied_l"] is None else round(row["applied_l"], 6),
            "suspected_excess_l": None if row["excess_l"] is None else round(row["excess_l"], 6),
            "target_variance_l": None if target is None else round(delivered - target, 6),
            "expected_variance_l": None if expected is None else round((row["metered_l"] or 0) - expected, 6),
            "unmetered_pump_seconds": round(row["unmetered_pump_seconds"] or 0, 6),
            "unknown_windows": row["unknown_windows"] or 0,
            "reconciliation_residual_l": None if not row["windows"] else round(delivered - (row["metered_l"] or 0), 6),
            "coverage": coverage}


def report(db, plot_id, now, plot, controller_state, limit=60):
    day = now.astimezone(IST).date().isoformat()
    day_row = db.execute("SELECT * FROM flow_daily WHERE plot_id = ? AND day = ?", (plot_id, day)).fetchone()
    today = totals(day_row)
    sum_expression = ", ".join(f"SUM({field}) AS {field}" for field in TOTAL_FIELDS)
    lifetime = totals(db.execute(f"SELECT {sum_expression} FROM flow_daily WHERE plot_id = ?", (plot_id,)).fetchone())
    days = daily_history(db, plot_id, 14)
    rows = db.execute("""SELECT * FROM flow_windows WHERE plot_id = ? ORDER BY sample_id DESC LIMIT ?""",
                      (plot_id, limit)).fetchall()
    windows = [{**json.loads(row["observation"]), "truth_label": row["truth_label"],
                "hydraulic_truth": row["hydraulic_truth"], "meter_fault": row["meter_fault"]} for row in rows]
    incidents = []
    for row in db.execute("SELECT * FROM flow_incidents WHERE plot_id = ? ORDER BY id DESC LIMIT 50", (plot_id,)):
        incident = dict(row)
        incident["evidence"] = json.loads(incident["evidence"])
        incident["description"] = DESCRIPTIONS[incident["kind"]]
        incidents.append(incident)
    runs = [json.loads(row["result"]) for row in db.execute("SELECT result FROM pump_runs ORDER BY ended_at DESC, id DESC LIMIT 20")]
    if controller_state["active_run"]:
        runs.insert(0, controller_state["active_run"])
    # Preserve and expose labelled detection outcomes, including grace/persistence
    # windows, rather than treating a simulator label as a prediction.
    outcomes = [dict(row) for row in db.execute("""SELECT truth_label, observed_condition,
        COALESCE(confirmed_condition, 'none') AS confirmed_condition, decision, COUNT(*) AS windows
        FROM (SELECT * FROM flow_windows WHERE plot_id = ? ORDER BY sample_id DESC LIMIT 500)
        GROUP BY truth_label, observed_condition, confirmed_condition, decision
        ORDER BY windows DESC, truth_label""", (plot_id,))]
    budget_used = controller_state["used_l"] if controller_state["budget_day"] == day else 0
    monitor = monitor_state(db, plot_id)
    latest = windows[0] if windows else None
    age = max(0, (now - parse_time(latest["observed_at"])).total_seconds()) if latest else None
    return {"source": "mock", "version": MONITOR_VERSION, "observed_at": now.isoformat(),
            "today": {"day": day, **today, "budget_used_l": round(budget_used, 6),
                      "pre_monitor_budget_l": round(max(0, budget_used - today["metered_l"]), 6),
                      "daily_allowance_l": plot.water_available_l},
            "lifetime": lifetime, "days": days, "latest": latest, "age_seconds": age,
            "stream_state": "waiting" if latest is None else "stale" if age > 25 else "live",
            "recent_windows": windows, "incidents": incidents, "active_incident_id": monitor["active_id"],
            "runs": [run_reconciliation(db, run) for run in runs],
            "evaluation": {"window_limit": 500, "windows": sum(item["windows"] for item in outcomes), "outcomes": outcomes}}
