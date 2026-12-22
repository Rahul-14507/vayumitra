import os
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from models import PlotConfig, SensorReading, SimulatorConfig
from simulator import SAMPLE_INTERVAL_SECONDS, simulate_sample
from weather import parse_time


PLOT_ID = 1
SCHEMA_VERSION = 4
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
            db.execute("INSERT OR IGNORE INTO plots VALUES (?, ?)", (PLOT_ID, PlotConfig().model_dump_json()))
            db.execute("INSERT OR IGNORE INTO simulator(plot_id, config, step) VALUES (?, ?, 0)", (PLOT_ID, SimulatorConfig().model_dump_json()))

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
            db.execute("UPDATE simulator SET step = 0, run_id = NULL WHERE plot_id = ?", (PLOT_ID,))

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
            row = db.execute("SELECT config, step, run_id FROM simulator WHERE plot_id = ?", (PLOT_ID,)).fetchone()
            old = SimulatorConfig.model_validate_json(row["config"])
            same_run = old.model_dump(exclude={"enabled"}) == config.model_dump(exclude={"enabled"})
            step, run_id = (row["step"], row["run_id"]) if same_run else (0, None)
            db.execute("UPDATE simulator SET config = ?, step = ?, run_id = ? WHERE plot_id = ?",
                       (config.model_dump_json(), step, run_id, PLOT_ID))
        return self.get_simulator()

    def get_simulation_run(self, run_id):
        with self.connection() as db:
            row = db.execute("SELECT * FROM simulation_runs WHERE plot_id = ? AND id = ?", (PLOT_ID, run_id)).fetchone()
        if row is None:
            return None
        return {**dict(row), "plot_config": json.loads(row["plot_config"]), "simulator_config": json.loads(row["simulator_config"])}

    def _insert_sample(self, db, readings: list[SensorReading], *, source: str, observed_at: datetime,
                       profile=None, sequence=None, interval_seconds=None, run_id=None, events=()):
        cursor = db.execute("""INSERT INTO samples(plot_id, observed_at, source, profile, sequence, interval_seconds, contract_version, run_id)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                            (PLOT_ID, observed_at.astimezone(timezone.utc).isoformat(), source, profile, sequence,
                             interval_seconds, SENSOR_CONTRACT_VERSION, run_id))
        sample_id = cursor.lastrowid
        db.executemany("""INSERT INTO readings(sample_id, sensor_id, value, unit, quality, depth_m, raw_value, raw_unit, quality_reason)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                       [(sample_id, reading.sensor_id, reading.value, reading.unit, reading.quality,
                         reading.depth_m, reading.raw_value, reading.raw_unit, reading.quality_reason) for reading in readings])
        db.executemany("INSERT INTO sample_events(sample_id, event_type, details) VALUES (?, ?, ?)",
                       [(sample_id, item.event_type, json.dumps(item.details, allow_nan=False)) for item in events])

    def sample_mock(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT config, step, run_id FROM simulator WHERE plot_id = ?", (PLOT_ID,)).fetchone()
            settings = SimulatorConfig.model_validate_json(row["config"])
            if not settings.enabled:
                return
            plot = PlotConfig.model_validate_json(db.execute("SELECT config FROM plots WHERE id = ?", (PLOT_ID,)).fetchone()[0])
            step = row["step"]
            now = datetime.now(timezone.utc)
            run_id = row["run_id"]
            if run_id is None:
                run_id = db.execute("""INSERT INTO simulation_runs(plot_id, started_at, plot_config, simulator_config)
                    VALUES (?, ?, ?, ?)""", (PLOT_ID, now.isoformat(), plot.model_dump_json(), settings.model_dump_json())).lastrowid
            readings, events = simulate_sample(plot, settings, step)
            self._insert_sample(db, readings, source="mock", observed_at=now, profile=settings.profile, sequence=step,
                                interval_seconds=SAMPLE_INTERVAL_SECONDS, run_id=run_id, events=events)
            db.execute("UPDATE simulator SET step = step + 1, run_id = ? WHERE plot_id = ?", (run_id, PLOT_ID))

    def get_samples(self, limit: int):
        with self.connection() as db:
            return self._read_samples(db, "SELECT * FROM samples WHERE plot_id = ? ORDER BY observed_at DESC, id DESC LIMIT ?",
                                      (PLOT_ID, limit))

    def _read_samples(self, db, selection, parameters):
        rows = db.execute(f"""SELECT s.*, r.sensor_id, r.value, r.unit, r.quality, r.depth_m, r.raw_value, r.raw_unit, r.quality_reason,
                json_extract(run.simulator_config, '$.connectivity') AS connectivity FROM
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
            if row["sensor_id"] is not None:
                sample["readings"].append({key: row[key] for key in (
                    "sensor_id", "value", "unit", "quality", "depth_m", "raw_value", "raw_unit", "quality_reason")})
        if samples:
            placeholders = ", ".join("?" for _ in samples)
            for row in db.execute(f"SELECT * FROM sample_events WHERE sample_id IN ({placeholders}) ORDER BY id", tuple(samples)):
                samples[row["sample_id"]]["events"].append({"id": row["id"], "event_type": row["event_type"], "details": json.loads(row["details"])})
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
