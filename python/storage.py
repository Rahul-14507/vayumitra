import os
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from models import IrrigationPolicy, PlotConfig, SensorReading, SimulatorConfig
from simulator import SAMPLE_INTERVAL_SECONDS, event, simulate_sample
import pump_control as pump
import flow_storage as flow
from weather import parse_time
from twin_et import IST


PLOT_ID = 1
SCHEMA_VERSION = 6
SENSOR_CONTRACT_VERSION = 2


class Storage:
    def __init__(self, path: Path):
        self.path = path

    @classmethod
    def default(cls):
        default_path = Path(__file__).resolve().parent.parent / "data" / "vayumitra.sqlite3"
        return cls(Path(os.environ.get("VAYUMITRA_DB_PATH", default_path)))

    @contextmanager
    def connection(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise RuntimeError(f"Unsupported database schema version {version}")
            if version == 0:
                db.execute("CREATE TABLE plots (id INTEGER PRIMARY KEY, config TEXT NOT NULL)")
                db.execute("CREATE TABLE simulator (plot_id INTEGER PRIMARY KEY REFERENCES plots(id), config TEXT NOT NULL, step INTEGER NOT NULL)")
                db.execute("""CREATE TABLE samples (
                    id INTEGER PRIMARY KEY, plot_id INTEGER NOT NULL REFERENCES plots(id),
                    observed_at TEXT NOT NULL, source TEXT NOT NULL, profile TEXT,
                    sequence INTEGER, interval_seconds INTEGER
                )""")
                db.execute("""CREATE TABLE readings (
                    sample_id INTEGER NOT NULL REFERENCES samples(id) ON DELETE CASCADE,
                    sensor_id TEXT NOT NULL, value REAL NOT NULL, unit TEXT NOT NULL,
                    quality TEXT NOT NULL, PRIMARY KEY (sample_id, sensor_id)
                )""")
                db.execute("CREATE INDEX samples_plot_time ON samples(plot_id, observed_at, id)")
                db.execute("PRAGMA user_version = 1")
            if version < 2:
                db.execute("""CREATE TABLE weather_cache (
                    provider TEXT NOT NULL, latitude REAL NOT NULL, longitude REAL NOT NULL,
                    fetched_at TEXT, forecast TEXT, last_attempt TEXT, error TEXT,
                    PRIMARY KEY (provider, latitude, longitude)
                )""")
                db.execute("PRAGMA user_version = 2")
            if version < 3:
                db.execute("""CREATE TABLE twin_runs (
                    provider TEXT NOT NULL, latitude REAL NOT NULL, longitude REAL NOT NULL,
                    generated_at TEXT NOT NULL, forecast_fetched_at TEXT NOT NULL, expires_at TEXT,
                    result TEXT NOT NULL, PRIMARY KEY (provider, latitude, longitude)
                )""")
                db.execute("PRAGMA user_version = 3")
            if version < 4:
                db.execute("""CREATE TABLE simulation_runs (
                    id INTEGER PRIMARY KEY, plot_id INTEGER NOT NULL REFERENCES plots(id),
                    started_at TEXT NOT NULL, plot_config TEXT NOT NULL, simulator_config TEXT NOT NULL
                )""")
                db.execute("ALTER TABLE simulator ADD COLUMN run_id INTEGER REFERENCES simulation_runs(id)")
                db.execute("ALTER TABLE samples ADD COLUMN contract_version INTEGER NOT NULL DEFAULT 1")
                db.execute("ALTER TABLE samples ADD COLUMN run_id INTEGER REFERENCES simulation_runs(id)")
                db.execute("""CREATE TABLE readings_v4 (
                    sample_id INTEGER NOT NULL REFERENCES samples(id) ON DELETE CASCADE,
                    sensor_id TEXT NOT NULL, value REAL, unit TEXT NOT NULL, quality TEXT NOT NULL,
                    depth_m REAL, raw_value REAL, raw_unit TEXT, quality_reason TEXT,
                    PRIMARY KEY (sample_id, sensor_id)
                )""")
                db.execute("""INSERT INTO readings_v4(sample_id, sensor_id, value, unit, quality)
                    SELECT sample_id, sensor_id, value, unit, quality FROM readings""")
                db.execute("DROP TABLE readings")
                db.execute("ALTER TABLE readings_v4 RENAME TO readings")
                db.execute("""CREATE TABLE sample_events (
                    id INTEGER PRIMARY KEY, sample_id INTEGER NOT NULL REFERENCES samples(id) ON DELETE CASCADE,
                    event_type TEXT NOT NULL, details TEXT NOT NULL
                )""")
                db.execute("CREATE INDEX sample_events_sample_id ON sample_events(sample_id)")
                # Historical steps belong to the previous contract. Begin a new run.
                db.execute("UPDATE simulator SET step = 0")
                db.execute("PRAGMA user_version = 4")
            if version < 5:
                db.execute("ALTER TABLE simulator ADD COLUMN field_state TEXT")
                db.execute("ALTER TABLE samples ADD COLUMN simulator_config TEXT")
                db.execute("""CREATE TABLE irrigation_control (
                    plot_id INTEGER PRIMARY KEY REFERENCES plots(id), policy TEXT NOT NULL, state TEXT NOT NULL
                )""")
                db.execute("""CREATE TABLE irrigation_plans (
                    id INTEGER PRIMARY KEY, plot_id INTEGER NOT NULL REFERENCES plots(id),
                    generated_at TEXT NOT NULL, run_id INTEGER REFERENCES simulation_runs(id),
                    control_revision INTEGER NOT NULL, result TEXT NOT NULL
                )""")
                db.execute("""CREATE TABLE pump_commands (
                    command_id TEXT PRIMARY KEY, recorded_at TEXT NOT NULL, request TEXT NOT NULL, result TEXT NOT NULL
                )""")
                db.execute("""CREATE TABLE pump_runs (
                    id TEXT PRIMARY KEY, ended_at TEXT NOT NULL, result TEXT NOT NULL
                )""")
                # Do not mix the old fixed-cycle mock flow with controller-driven samples.
                db.execute("UPDATE simulator SET step = 0, run_id = NULL")
                db.execute("PRAGMA user_version = 5")
            if version < 6:
                flow.initialize_schema(db)
                db.execute("PRAGMA user_version = 6")
            db.execute("INSERT OR IGNORE INTO plots VALUES (?, ?)", (PLOT_ID, PlotConfig().model_dump_json()))
            db.execute("INSERT OR IGNORE INTO simulator(plot_id, config, step) VALUES (?, ?, 0)", (PLOT_ID, SimulatorConfig().model_dump_json()))
            flow.ensure_monitor(db, PLOT_ID)
            now = datetime.now(timezone.utc)
            db.execute("INSERT OR IGNORE INTO irrigation_control VALUES (?, ?, ?)",
                       (PLOT_ID, IrrigationPolicy().model_dump_json(), json.dumps(pump.new_state(now))))
            policy, state = self._control(db)
            if state["active_run"]:
                self._finish_run(db, pump.stop(state, now, "restart-fail-off", fault=True))
            else:
                pump.invalidate_plan(state)
            self._finish_run(db, pump.roll_day(state, now))
            self._save_control(db, policy, state)

    def _control(self, db):
        row = db.execute("SELECT policy, state FROM irrigation_control WHERE plot_id = ?", (PLOT_ID,)).fetchone()
        return IrrigationPolicy.model_validate_json(row["policy"]), json.loads(row["state"])

    def _save_control(self, db, policy, state):
        db.execute("UPDATE irrigation_control SET policy = ?, state = ? WHERE plot_id = ?",
                   (policy.model_dump_json(), json.dumps(state, allow_nan=False), PLOT_ID))

    def _finish_run(self, db, run):
        if run:
            db.execute("INSERT INTO pump_runs VALUES (?, ?, ?)", (run["id"], run["ended_at"], json.dumps(run, allow_nan=False)))

    def _invalidate_control(self, db, now, reason, *, stop_active=True):
        policy, state = self._control(db)
        if state["active_run"] and stop_active:
            self._finish_run(db, pump.stop(state, now, reason))
        else:
            pump.invalidate_plan(state)
        self._save_control(db, policy, state)

    def _active_plan(self, db, state, run_id):
        if state["plan_id"] is None:
            return None
        row = db.execute("SELECT * FROM irrigation_plans WHERE id = ?", (state["plan_id"],)).fetchone()
        if row is None or row["run_id"] != run_id or row["control_revision"] != state["revision"]:
            return None
        return {**json.loads(row["result"]), "id": row["id"]}

    def get_schedule_context(self):
        with self.connection() as db:
            db.execute("BEGIN")
            policy, state = self._control(db)
            row = db.execute("SELECT run_id, config FROM simulator WHERE plot_id = ?", (PLOT_ID,)).fetchone()
            return policy, state, row["run_id"], SimulatorConfig.model_validate_json(row["config"])

    def save_schedule(self, plan, revision, run_id, now=None):
        now = now or datetime.now(timezone.utc)
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            policy, state = self._control(db)
            self._finish_run(db, pump.roll_day(state, now))
            current_run = db.execute("SELECT run_id FROM simulator WHERE plot_id = ?", (PLOT_ID,)).fetchone()[0]
            if current_run != run_id or state["revision"] != revision or parse_time(plan["expires_at"]) <= now:
                self._save_control(db, policy, state)
                return None
            if plan.get("sample_id") is not None:
                sample = db.execute("SELECT run_id, observed_at, source FROM samples WHERE id = ?", (plan["sample_id"],)).fetchone()
                if sample is None or sample["run_id"] != run_id or sample["source"] != "mock" or (now - parse_time(sample["observed_at"])).total_seconds() > 60:
                    self._save_control(db, policy, state)
                    return None
            cursor = db.execute("""INSERT INTO irrigation_plans(plot_id, generated_at, run_id, control_revision, result)
                VALUES (?, ?, ?, ?, ?)""", (PLOT_ID, plan["generated_at"], run_id, revision, json.dumps(plan, allow_nan=False)))
            state["plan_id"] = cursor.lastrowid
            self._save_control(db, policy, state)
            return {**plan, "id": cursor.lastrowid}

    def _sample_fresh(self, db, run_id, now):
        if run_id is None:
            return False
        row = db.execute("SELECT observed_at FROM samples WHERE plot_id = ? AND source = 'mock' AND run_id = ? ORDER BY id DESC LIMIT 1",
                         (PLOT_ID, run_id)).fetchone()
        return row is not None and 0 <= (now - parse_time(row["observed_at"])).total_seconds() <= 45

    def get_irrigation_status(self, now=None):
        now = now or datetime.now(timezone.utc)
        with self.connection() as db:
            db.execute("BEGIN")
            policy, state = self._control(db)
            plot = PlotConfig.model_validate_json(db.execute("SELECT config FROM plots WHERE id = ?", (PLOT_ID,)).fetchone()[0])
            simulator = db.execute("SELECT run_id, config FROM simulator WHERE plot_id = ?", (PLOT_ID,)).fetchone()
            settings = SimulatorConfig.model_validate_json(simulator["config"])
            row = db.execute("SELECT * FROM irrigation_plans WHERE plot_id = ? ORDER BY id DESC LIMIT 1", (PLOT_ID,)).fetchone()
            plan = {**json.loads(row["result"]), "id": row["id"]} if row else None
            active = self._active_plan(db, state, simulator["run_id"])
            valid = bool(active and active["status"] == "ready" and parse_time(active["expires_at"]) > now)
            runs = [json.loads(row["result"]) for row in db.execute("SELECT result FROM pump_runs ORDER BY ended_at DESC, id DESC LIMIT 20")]
            commands = [json.loads(row["result"]) for row in db.execute("SELECT result FROM pump_commands ORDER BY recorded_at DESC, command_id DESC LIMIT 20")]
            fresh = self._sample_fresh(db, simulator["run_id"], now)
            flow_ready = flow.current_start_allowed(db, PLOT_ID)
            flow_health = flow.monitor_state(db, PLOT_ID)
            rain = db.execute("""SELECT r.value FROM samples s JOIN readings r ON r.sample_id = s.id
                WHERE s.run_id = ? AND r.sensor_id = 'rain_detected' AND r.quality IN ('valid', 'simulated')
                ORDER BY s.id DESC LIMIT 1""", (simulator["run_id"],)).fetchone()
        used = state["used_l"] if state["budget_day"] == now.astimezone(IST).date().isoformat() else 0
        start_hold = None
        if not state["active_run"]:
            if state["fault"]:
                start_hold = "Protective stop must be reset."
            elif policy.mode == "manual":
                start_hold = "Manual mode; recommendations are advisory."
            elif not settings.enabled or not fresh:
                start_hold = "Waiting for fresh simulated sensor readings."
            elif not flow_ready:
                start_hold = "Waiting for a valid meter reading and safe pump-off flow."
            elif flow_health["active_kind"]:
                start_hold = "A flow anomaly is active; automatic starts are held."
            elif rain and rain[0] == 1:
                start_hold = "Automatic watering held while rain is detected."
            elif not valid:
                start_hold = "Waiting for a current plan."
            elif not active.get("automatic_eligible"):
                start_hold = "A usable current soil observation is required for automatic watering."
            elif not active["recommended"]["actions"]:
                start_hold = "The current plan recommends waiting."
            elif parse_time(active["recommended"]["actions"][0]["start_at"]) > now:
                start_hold = "Waiting for the recommended start time."
            else:
                start_hold = "Ready for evaluation at the next simulator interval."
        return {"source": "mock", "observed_at": now.isoformat(), "policy": policy.model_dump(), "mode": policy.mode,
                "phase": pump.phase(state), "fault": state["fault"], "last_reason": state["last_reason"],
                "active_run": state["active_run"], "last_stop_at": state["last_stop_at"],
                "used_l": round(used, 6), "daily_allowance_l": plot.water_available_l,
                "remaining_l": round(max(0, plot.water_available_l - used), 6),
                "simulator_enabled": settings.enabled, "samples_fresh": fresh,
                "flow_start_ready": flow_ready,
                "plan": plan, "plan_valid": valid, "automatic_hold": start_hold, "recent_runs": runs, "recent_commands": commands}

    def update_irrigation_policy(self, update, now=None):
        now = now or datetime.now(timezone.utc)
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            old, state = self._control(db)
            policy = update.policy
            if (old.profile != policy.profile or old.mode != policy.mode) and not update.confirm_mode_change:
                raise ValueError("Confirm the farm profile or operating mode change")
            if old != policy:
                if state["active_run"]:
                    self._finish_run(db, pump.stop(state, now, "policy-changed"))
                else:
                    pump.invalidate_plan(state)
                self._save_control(db, policy, state)
        return self.get_irrigation_status(now)

    def pump_command(self, request, now=None):
        now = now or datetime.now(timezone.utc)
        payload = request.model_dump(mode="json")
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT request, result FROM pump_commands WHERE command_id = ?", (request.command_id,)).fetchone()
            if existing:
                if json.loads(existing["request"]) != payload:
                    raise ValueError("Command identifier is already used")
                return {**json.loads(existing["result"]), "duplicate": True}
            policy, state = self._control(db)
            self._finish_run(db, pump.roll_day(state, now))
            plot = PlotConfig.model_validate_json(db.execute("SELECT config FROM plots WHERE id = ?", (PLOT_ID,)).fetchone()[0])
            simulator = db.execute("SELECT run_id, config FROM simulator WHERE plot_id = ?", (PLOT_ID,)).fetchone()
            settings = SimulatorConfig.model_validate_json(simulator["config"])
            fresh = self._sample_fresh(db, simulator["run_id"], now)
            accepted, reason, run = pump.command(state, policy, plot, settings, request, now, fresh,
                flow_start_ready=flow.current_start_allowed(db, PLOT_ID),
                flow_reset_ready=flow.reset_allowed(db, PLOT_ID, state["fault"]) and
                (fresh or state["fault"] not in ("unexpected-flow", "meter-unavailable")))
            self._finish_run(db, run)
            result = {"command_id": request.command_id, "action": request.action, "accepted": accepted,
                      "reason": reason, "phase": pump.phase(state), "recorded_at": now.isoformat()}
            db.execute("INSERT INTO pump_commands VALUES (?, ?, ?, ?)",
                       (request.command_id, now.isoformat(), json.dumps(payload), json.dumps(result)))
            self._save_control(db, policy, state)
            return result

    def fail_off(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            policy, state = self._control(db)
            if state["active_run"]:
                self._finish_run(db, pump.stop(state, datetime.now(timezone.utc), "app-shutdown", fault=True))
                self._save_control(db, policy, state)

    def get_flow_status(self, limit=60, now=None):
        now = now or datetime.now(timezone.utc)
        with self.connection() as db:
            db.execute("BEGIN")
            _, state = self._control(db)
            plot = PlotConfig.model_validate_json(db.execute("SELECT config FROM plots WHERE id = ?", (PLOT_ID,)).fetchone()[0])
            return flow.report(db, PLOT_ID, now, plot, state, limit)

    def get_daily_flow_history(self, limit=7):
        with self.connection() as db:
            return flow.daily_history(db, PLOT_ID, limit)

    def get_flow_health(self):
        with self.connection() as db:
            state = flow.monitor_state(db, PLOT_ID)
            return {"kind": state["active_kind"], "severity": state["active_severity"],
                    "start_ready": flow.current_start_allowed(db, PLOT_ID)}

    def get_plot(self):
        with self.connection() as db:
            return PlotConfig.model_validate_json(db.execute("SELECT config FROM plots WHERE id = ?", (PLOT_ID,)).fetchone()[0])

    def update_plot(self, config: PlotConfig):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            self._update_plot(db, config)
        return config

    def _update_plot(self, db, config):
        previous = PlotConfig.model_validate_json(db.execute("SELECT config FROM plots WHERE id = ?", (PLOT_ID,)).fetchone()[0])
        db.execute("UPDATE plots SET config = ? WHERE id = ?", (config.model_dump_json(), PLOT_ID))
        if previous != config:
            self._invalidate_control(db, datetime.now(timezone.utc), "plot-configuration-changed")
            db.execute("UPDATE simulator SET step = 0, run_id = NULL, field_state = NULL WHERE plot_id = ?", (PLOT_ID,))

    def update_plot_fields(self, fields):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = PlotConfig.model_validate_json(db.execute("SELECT config FROM plots WHERE id = ?", (PLOT_ID,)).fetchone()[0])
            config = PlotConfig.model_validate({**previous.model_dump(), **fields})
            self._update_plot(db, config)
        return config

    def get_simulator(self):
        with self.connection() as db:
            row = db.execute("SELECT config, step, run_id FROM simulator WHERE plot_id = ?", (PLOT_ID,)).fetchone()
            return {**SimulatorConfig.model_validate_json(row["config"]).model_dump(), "next_step": row["step"],
                    "run_id": row["run_id"], "interval_seconds": SAMPLE_INTERVAL_SECONDS}

    def update_simulator(self, config: SimulatorConfig):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT config, step, run_id, field_state FROM simulator WHERE plot_id = ?", (PLOT_ID,)).fetchone()
            old = SimulatorConfig.model_validate_json(row["config"])
            same_run = (old.profile, old.seed) == (config.profile, config.seed)
            step, run_id, field_state = (row["step"], row["run_id"], row["field_state"]) if same_run else (0, None, None)
            if old != config:
                # Fault and connectivity changes preserve the actual field and a latched manual run.
                self._invalidate_control(db, datetime.now(timezone.utc),
                                         "simulator-paused" if not config.enabled else "simulation-run-changed",
                                         stop_active=not same_run or not config.enabled)
            db.execute("UPDATE simulator SET config = ?, step = ?, run_id = ?, field_state = ? WHERE plot_id = ?",
                       (config.model_dump_json(), step, run_id, field_state, PLOT_ID))
        return self.get_simulator()

    def get_simulation_run(self, run_id):
        with self.connection() as db:
            row = db.execute("SELECT * FROM simulation_runs WHERE plot_id = ? AND id = ?", (PLOT_ID, run_id)).fetchone()
        if row is None:
            return None
        return {**dict(row), "plot_config": json.loads(row["plot_config"]), "simulator_config": json.loads(row["simulator_config"])}

    def _insert_sample(self, db, readings: list[SensorReading], *, source: str, observed_at: datetime,
                       profile=None, sequence=None, interval_seconds=None, run_id=None, events=(), simulator_config=None):
        cursor = db.execute("""INSERT INTO samples(plot_id, observed_at, source, profile, sequence, interval_seconds, contract_version, run_id, simulator_config)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (PLOT_ID, observed_at.astimezone(timezone.utc).isoformat(), source, profile, sequence,
                             interval_seconds, SENSOR_CONTRACT_VERSION, run_id, simulator_config))
        sample_id = cursor.lastrowid
        db.executemany("""INSERT INTO readings(sample_id, sensor_id, value, unit, quality, depth_m, raw_value, raw_unit, quality_reason)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                       [(sample_id, reading.sensor_id, reading.value, reading.unit, reading.quality,
                         reading.depth_m, reading.raw_value, reading.raw_unit, reading.quality_reason) for reading in readings])
        self._append_events(db, sample_id, events)
        return sample_id

    def _append_events(self, db, sample_id, events):
        db.executemany("INSERT INTO sample_events(sample_id, event_type, details) VALUES (?, ?, ?)",
                       [(sample_id, item.event_type, json.dumps(item.details, allow_nan=False)) for item in events])

    def sample_mock(self, now=None):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT config, step, run_id, field_state FROM simulator WHERE plot_id = ?", (PLOT_ID,)).fetchone()
            settings = SimulatorConfig.model_validate_json(row["config"])
            now = now or datetime.now(timezone.utc)
            policy, state = self._control(db)
            self._finish_run(db, pump.roll_day(state, now))
            if not settings.enabled:
                if state["active_run"]:
                    self._finish_run(db, pump.stop(state, now, "simulator-paused", fault=True))
                self._save_control(db, policy, state)
                return
            plot = PlotConfig.model_validate_json(db.execute("SELECT config FROM plots WHERE id = ?", (PLOT_ID,)).fetchone()[0])
            step = row["step"]
            run_id = row["run_id"]
            if run_id is None:
                run_id = db.execute("""INSERT INTO simulation_runs(plot_id, started_at, plot_config, simulator_config)
                    VALUES (?, ?, ?, ?)""", (PLOT_ID, now.isoformat(), plot.model_dump_json(), settings.model_dump_json())).lastrowid
            field_state = json.loads(row["field_state"]) if row["field_state"] else {}
            # Honor a recent wetness reading before spending any more automatic water.
            last_rain = db.execute("""SELECT r.value FROM samples s JOIN readings r ON r.sample_id = s.id
                WHERE s.run_id = ? AND r.sensor_id = 'rain_detected' AND r.quality IN ('valid', 'simulated')
                ORDER BY s.id DESC LIMIT 1""", (run_id,)).fetchone()
            if state["active_run"] and state["active_run"]["mode"] == "auto" and last_rain and last_rain[0] == 1:
                self._finish_run(db, pump.stop(state, now, "rain-detected"))
            control, finished = pump.interval(state, policy, plot, settings, now, step)
            readings, events = simulate_sample(plot, settings, step, control=control, field_state=field_state)
            if finished:
                self._finish_run(db, finished)
                events.append(event("pump", state="off", reason=finished["stop_reason"], run_id=finished["id"],
                                    delivered_l=round(finished["delivered_l"], 6)))
            sample_id = self._insert_sample(db, readings, source="mock", observed_at=now, profile=settings.profile, sequence=step,
                                interval_seconds=SAMPLE_INTERVAL_SECONDS, run_id=run_id, events=events,
                                simulator_config=settings.model_dump_json())
            observation, alerts, protect = flow.record_window(db, PLOT_ID, run_id, sample_id, now, plot, policy, control,
                finished["stop_reason"] if finished else None)
            events = [event("alert", **alert) for alert in alerts]
            if protect:
                action = "already-locked"
                if finished and finished["stop_reason"] == observation["confirmed_condition"]:
                    action = "pump-stopped"
                elif not state["fault"]:
                    stopped = pump.stop(state, now, observation["confirmed_condition"], fault=True)
                    self._finish_run(db, stopped)
                    action = "pump-stopped" if stopped else "controller-locked"
                    events.append(event("pump", state="off", reason=observation["confirmed_condition"],
                                        run_id=stopped["id"] if stopped else None, incident_id=observation["incident_id"]))
                flow.mark_protection(db, observation["incident_id"], action)
            plan = self._active_plan(db, state, run_id)
            wet = any(reading.sensor_id == "rain_detected" and reading.value == 1 for reading in readings)
            soil_available = any(reading.sensor_id in ("soil_moisture_shallow", "soil_moisture_deep") and
                                 reading.quality in ("valid", "simulated") and reading.value is not None for reading in readings)
            flow_ready = observation["meter_quality"] == "valid" and observation["observed_condition"] != "unexpected-flow"
            if plan and not wet and soil_available and flow_ready and observation["incident_id"] is None and (now - parse_time(plan.get("sample_at", plan["generated_at"]))).total_seconds() <= 60:
                command_id = pump.auto_start(state, policy, plot, settings, now, True, plan)
                if command_id:
                    ack = {"command_id": command_id, "action": "start", "accepted": True, "reason": "auto-start", "phase": pump.phase(state),
                           "recorded_at": now.isoformat()}
                    db.execute("INSERT INTO pump_commands VALUES (?, ?, ?, ?)",
                               (command_id, now.isoformat(), json.dumps({"action": "start", "plan_id": plan["id"], "source": "scheduler"}),
                                json.dumps(ack)))
                    events.append(event("pump", state="on", reason="auto-start", run_id=command_id, plan_id=plan["id"]))
            self._append_events(db, sample_id, events)
            db.execute("UPDATE simulator SET step = step + 1, run_id = ?, field_state = ? WHERE plot_id = ?",
                       (run_id, json.dumps(field_state, allow_nan=False), PLOT_ID))
            self._save_control(db, policy, state)

    def get_samples(self, limit: int):
        with self.connection() as db:
            return self._read_samples(db, "SELECT * FROM samples WHERE plot_id = ? ORDER BY observed_at DESC, id DESC LIMIT ?",
                                      (PLOT_ID, limit))

    def _read_samples(self, db, selection, parameters):
        rows = db.execute(f"""SELECT s.*, r.sensor_id, r.value, r.unit, r.quality, r.depth_m, r.raw_value, r.raw_unit, r.quality_reason,
                COALESCE(json_extract(s.simulator_config, '$.connectivity'), json_extract(run.simulator_config, '$.connectivity')) AS connectivity FROM
                ({selection}) s
                LEFT JOIN readings r ON r.sample_id = s.id
                LEFT JOIN simulation_runs run ON run.id = s.run_id
                ORDER BY s.observed_at DESC, s.id DESC, r.sensor_id""", parameters).fetchall()
        samples = {}
        for row in rows:
            sample = samples.setdefault(row["id"], {key: row[key] for key in (
                "id", "plot_id", "observed_at", "source", "profile", "sequence", "interval_seconds", "contract_version", "run_id", "connectivity")})
            sample.setdefault("readings", [])
            sample.setdefault("events", [])
            if row["simulator_config"] is not None and "simulator_config" not in sample:
                sample["simulator_config"] = json.loads(row["simulator_config"])
            if row["sensor_id"] is not None:
                sample["readings"].append({key: row[key] for key in (
                    "sensor_id", "value", "unit", "quality", "depth_m", "raw_value", "raw_unit", "quality_reason")})
        if samples:
            placeholders = ", ".join("?" for _ in samples)
            for row in db.execute(f"SELECT * FROM sample_events WHERE sample_id IN ({placeholders}) ORDER BY id", tuple(samples)):
                samples[row["sample_id"]]["events"].append({"id": row["id"], "event_type": row["event_type"], "details": json.loads(row["details"])})
            for row in db.execute(f"SELECT sample_id, observation FROM flow_windows WHERE sample_id IN ({placeholders})", tuple(samples)):
                samples[row["sample_id"]]["flow"] = json.loads(row["observation"])
        return list(samples.values())

    def get_twin_inputs(self, now):
        """Read one consistent plot/run and bounded history for a model calculation."""
        with self.connection() as db:
            db.execute("BEGIN")
            plot = PlotConfig.model_validate_json(db.execute("SELECT config FROM plots WHERE id = ?", (PLOT_ID,)).fetchone()[0])
            latest = db.execute("SELECT * FROM samples WHERE plot_id = ? AND observed_at <= ? ORDER BY observed_at DESC, id DESC LIMIT 1",
                                (PLOT_ID, now.isoformat())).fetchone()
            if latest is None:
                return plot, [], []
            active_run = db.execute("SELECT run_id FROM simulator WHERE plot_id = ?", (PLOT_ID,)).fetchone()[0]
            if latest["source"] == "mock" and latest["run_id"] != active_run:
                return plot, [], []
            common = (PLOT_ID, latest["source"], latest["run_id"], latest["id"])
            # Two hours of state correction, bounded by the normal ten-second cadence.
            cutoff = (parse_time(latest["observed_at"]) - timedelta(hours=2)).isoformat()
            history = self._read_samples(db, """SELECT * FROM samples WHERE plot_id = ? AND source = ?
                AND run_id IS ? AND id <= ? AND observed_at >= ? ORDER BY observed_at DESC, id DESC LIMIT 900""",
                (*common, cutoff))
            # Compact hourly atmospheric statistics keep the API inexpensive on the UNO Q.
            rows = db.execute("""SELECT (CAST(strftime('%s', s.observed_at) AS INTEGER) + 19800) / 3600 AS hour,
                r.sensor_id, AVG(r.value) AS average, MIN(r.value) AS minimum, MAX(r.value) AS maximum, COUNT(*) AS count
                FROM samples s JOIN readings r ON r.sample_id = s.id
                WHERE s.plot_id = ? AND s.source = ? AND s.run_id IS ? AND s.id <= ? AND s.observed_at >= ?
                AND r.quality IN ('simulated', 'valid') AND (
                    (r.sensor_id = 'air_temperature' AND r.value BETWEEN -40 AND 65) OR
                    (r.sensor_id = 'air_humidity' AND r.value BETWEEN 0 AND 100) OR
                    (r.sensor_id = 'air_pressure' AND r.value BETWEEN 300 AND 1100) OR
                    (r.sensor_id = 'solar_intensity' AND r.value BETWEEN 0 AND 100))
                GROUP BY hour, r.sensor_id ORDER BY hour""",
                (*common, (now - timedelta(hours=25)).isoformat())).fetchall()
            hourly = {}
            for row in rows:
                start = datetime.fromtimestamp(row["hour"] * 3600 - 19800, timezone.utc).isoformat()
                hourly.setdefault(start, {"start_at": start, "readings": {}})["readings"][row["sensor_id"]] = {
                    key: row[key] for key in ("average", "minimum", "maximum", "count")}
        return plot, history, list(hourly.values())

    def weather_cache(self, provider, latitude, longitude):
        with self.connection() as db:
            row = db.execute("""SELECT * FROM weather_cache WHERE provider = ?
                AND latitude = ? AND longitude = ?""", (provider, latitude, longitude)).fetchone()
        if row is None:
            return {}
        result = dict(row)
        result["forecast"] = json.loads(result["forecast"]) if result["forecast"] else None
        return result

    def save_weather(self, provider, latitude, longitude, attempted_at, forecast=None, error=None):
        with self.connection() as db:
            if forecast is not None:
                db.execute("""INSERT INTO weather_cache VALUES (?, ?, ?, ?, ?, ?, NULL)
                    ON CONFLICT(provider, latitude, longitude) DO UPDATE SET
                    fetched_at = excluded.fetched_at, forecast = excluded.forecast,
                    last_attempt = excluded.last_attempt, error = NULL""",
                    (provider, latitude, longitude, attempted_at, json.dumps(forecast, allow_nan=False), attempted_at))
            else:
                db.execute("""INSERT INTO weather_cache(provider, latitude, longitude, last_attempt, error)
                    VALUES (?, ?, ?, ?, ?) ON CONFLICT(provider, latitude, longitude)
                    DO UPDATE SET last_attempt = excluded.last_attempt, error = excluded.error""",
                    (provider, latitude, longitude, attempted_at, error))

    def expire_google_weather(self, cutoff):
        with self.connection() as db:
            db.execute("""UPDATE weather_cache SET forecast = NULL, fetched_at = NULL
                WHERE provider = 'google' AND fetched_at <= ?""", (cutoff,))
            db.execute("DELETE FROM twin_runs WHERE provider = 'google' AND forecast_fetched_at <= ?", (cutoff,))

    def save_twin_runs(self, result):
        location = result.get("location")
        if not location:
            return
        with self.connection() as db:
            for provider in result["providers"]:
                if provider["status"] != "ready":
                    continue
                # The local estimate has no external forecast or retention expiry.
                fetched_at = provider["fetched_at"] or result["generated_at"]
                expiry = (parse_time(fetched_at) + timedelta(hours=1)).isoformat() if provider["provider"] == "google" else None
                if expiry and parse_time(expiry) <= datetime.now(timezone.utc):
                    continue
                payload = {**{key: value for key, value in result.items() if key != "providers"}, "provider_result": provider}
                db.execute("""INSERT INTO twin_runs VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(provider, latitude, longitude) DO UPDATE SET
                    generated_at = excluded.generated_at, forecast_fetched_at = excluded.forecast_fetched_at,
                    expires_at = excluded.expires_at, result = excluded.result
                    WHERE excluded.generated_at >= twin_runs.generated_at""",
                    (provider["provider"], location["latitude"], location["longitude"], result["generated_at"],
                     fetched_at, expiry, json.dumps(payload, allow_nan=False)))
