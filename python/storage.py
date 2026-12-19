import os
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from models import PlotConfig, SensorReading, SimulatorConfig
from simulator import SAMPLE_INTERVAL_SECONDS, simulate_readings
from weather import parse_time


PLOT_ID = 1
SCHEMA_VERSION = 3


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
            db.execute("INSERT OR IGNORE INTO plots VALUES (?, ?)", (PLOT_ID, PlotConfig().model_dump_json()))
            db.execute("INSERT OR IGNORE INTO simulator VALUES (?, ?, 0)", (PLOT_ID, SimulatorConfig().model_dump_json()))

    def get_plot(self):
        with self.connection() as db:
            return PlotConfig.model_validate_json(db.execute("SELECT config FROM plots WHERE id = ?", (PLOT_ID,)).fetchone()[0])

    def update_plot(self, config: PlotConfig):
        with self.connection() as db:
            db.execute("UPDATE plots SET config = ? WHERE id = ?", (config.model_dump_json(), PLOT_ID))
        return config

    def update_plot_fields(self, fields):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = PlotConfig.model_validate_json(db.execute("SELECT config FROM plots WHERE id = ?", (PLOT_ID,)).fetchone()[0])
            config = PlotConfig.model_validate({**previous.model_dump(), **fields})
            db.execute("UPDATE plots SET config = ? WHERE id = ?", (config.model_dump_json(), PLOT_ID))
        return config

    def get_simulator(self):
        with self.connection() as db:
            row = db.execute("SELECT config, step FROM simulator WHERE plot_id = ?", (PLOT_ID,)).fetchone()
            return {**SimulatorConfig.model_validate_json(row["config"]).model_dump(), "next_step": row["step"], "interval_seconds": SAMPLE_INTERVAL_SECONDS}

    def update_simulator(self, config: SimulatorConfig):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT config, step FROM simulator WHERE plot_id = ?", (PLOT_ID,)).fetchone()
            old = SimulatorConfig.model_validate_json(row["config"])
            step = row["step"] if (old.profile, old.seed) == (config.profile, config.seed) else 0
            db.execute("UPDATE simulator SET config = ?, step = ? WHERE plot_id = ?", (config.model_dump_json(), step, PLOT_ID))
        return self.get_simulator()

    def _insert_sample(self, db, readings: list[SensorReading], *, source: str, observed_at: datetime, profile=None, sequence=None, interval_seconds=None):
        cursor = db.execute("INSERT INTO samples(plot_id, observed_at, source, profile, sequence, interval_seconds) VALUES (?, ?, ?, ?, ?, ?)",
                            (PLOT_ID, observed_at.astimezone(timezone.utc).isoformat(), source, profile, sequence, interval_seconds))
        db.executemany("INSERT INTO readings VALUES (?, ?, ?, ?, ?)",
                       [(cursor.lastrowid, reading.sensor_id, reading.value, reading.unit, reading.quality) for reading in readings])

    def sample_mock(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT config, step FROM simulator WHERE plot_id = ?", (PLOT_ID,)).fetchone()
            settings = SimulatorConfig.model_validate_json(row["config"])
            if not settings.enabled:
                return
            plot = PlotConfig.model_validate_json(db.execute("SELECT config FROM plots WHERE id = ?", (PLOT_ID,)).fetchone()[0])
            step = row["step"]
            self._insert_sample(db, simulate_readings(plot, settings, step), source="mock", observed_at=datetime.now(timezone.utc),
                                profile=settings.profile, sequence=step, interval_seconds=SAMPLE_INTERVAL_SECONDS)
            db.execute("UPDATE simulator SET step = step + 1 WHERE plot_id = ?", (PLOT_ID,))

    def get_samples(self, limit: int):
        with self.connection() as db:
            rows = db.execute("""SELECT s.*, r.sensor_id, r.value, r.unit, r.quality FROM
                (SELECT * FROM samples WHERE plot_id = ? ORDER BY observed_at DESC, id DESC LIMIT ?) s
                JOIN readings r ON r.sample_id = s.id
                ORDER BY s.observed_at DESC, s.id DESC, r.sensor_id""", (PLOT_ID, limit)).fetchall()
        samples = {}
        for row in rows:
            sample = samples.setdefault(row["id"], {key: row[key] for key in ("id", "plot_id", "observed_at", "source", "profile", "sequence", "interval_seconds")})
            sample.setdefault("readings", []).append({key: row[key] for key in ("sensor_id", "value", "unit", "quality")})
        return list(samples.values())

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
                fetched_at = provider["fetched_at"]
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
