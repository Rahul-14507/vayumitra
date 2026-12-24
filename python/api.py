import asyncio
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from runtime_status import RuntimeStatus
from mobile_camera import get_mobile_camera
from models import PlotConfig, PolicyUpdate, PumpCommand, SimulatorConfig, WeatherLocation
from simulator import SAMPLE_INTERVAL_SECONDS
from storage import Storage
from weather import WeatherService, indian_region, utc_now
from twin import build_twin
from irrigation import build_schedule
from overview import overview_snapshot


STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(runtime: RuntimeStatus, storage: Storage | None = None) -> FastAPI:
    camera = get_mobile_camera()
    storage = storage or Storage.default()
    weather = WeatherService(storage)
    scheduler_lock = threading.Lock()

    def calculate_schedule():
        if not scheduler_lock.acquire(blocking=False):
            return None
        try:
            now = utc_now()
            policy, state, run_id, settings = storage.get_schedule_context()
            plot, samples, hourly = storage.get_twin_inputs(now)
            twin = build_twin(plot, samples[0] if samples else None, weather.snapshot(), now, history=samples, hourly=hourly)
            plan = build_schedule(plot, twin, policy, state, now)
            layers = twin.get("root_state", {}).get("layers", [])
            flow_health = storage.get_flow_health()
            plan["flow_health"] = flow_health
            plan["automatic_eligible"] = bool(settings.enabled and twin.get("initial_source") == "mock"
                and twin.get("sample_age_seconds", 999) <= 45 and any(layer["input_quality"] == "usable" for layer in layers)
                and flow_health["start_ready"] and not flow_health["kind"] and not state["fault"])
            if flow_health["kind"]:
                plan["confidence"] = "low"
                plan["reason"] = f"{plan['reason']} Automatic starts are held while the flow anomaly is active."
            return storage.save_schedule(plan, state["revision"], run_id)
        finally:
            scheduler_lock.release()

    @asynccontextmanager
    async def lifespan(app):
        await asyncio.to_thread(storage.initialize)
        await asyncio.to_thread(storage.sample_mock)
        stop = asyncio.Event()

        async def collect():
            while not stop.is_set():
                try:
                    await asyncio.wait_for(stop.wait(), SAMPLE_INTERVAL_SECONDS)
                except TimeoutError:
                    try:
                        await asyncio.to_thread(storage.sample_mock)
                    except Exception:
                        logging.getLogger(__name__).exception("Could not store mock sample")

        async def refresh_weather():
            while not stop.is_set():
                try:
                    await asyncio.to_thread(weather.refresh)
                except Exception:
                    logging.getLogger(__name__).exception("Weather refresh failed")
                try:
                    await asyncio.wait_for(stop.wait(), 60)
                except TimeoutError:
                    pass

        async def schedule_irrigation():
            while not stop.is_set():
                try:
                    await asyncio.to_thread(calculate_schedule)
                except Exception:
                    logging.getLogger(__name__).exception("Irrigation schedule calculation failed")
                try:
                    await asyncio.wait_for(stop.wait(), 30)
                except TimeoutError:
                    pass

        tasks = [asyncio.create_task(collect()), asyncio.create_task(refresh_weather()), asyncio.create_task(schedule_irrigation())]
        try:
            yield
        finally:
            stop.set()
            await asyncio.gather(*tasks)
            await asyncio.to_thread(storage.fail_off)

    app = FastAPI(title="Vayumitra", version="0.1.0", lifespan=lifespan)

    @app.get("/api/health")
    def health(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return {"status": "ready", "service": "vayumitra"}

    @app.get("/api/status")
    def status(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return runtime.snapshot()

    @app.get("/api/hardware")
    def hardware_status(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return runtime.hardware.snapshot()

    @app.get("/api/camera")
    def camera_status(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return camera.snapshot()

    @app.post("/api/camera/capture")
    def camera_capture():
        return camera.capture_snapshot()

    @app.post("/api/camera/interval")
    def camera_interval(payload: dict):
        seconds = payload.get("interval_seconds")
        if not isinstance(seconds, (int, float)) or seconds < 10:
            raise HTTPException(status_code=400, detail="interval_seconds must be >= 10")
        return {"snapshot_interval_seconds": camera.set_interval(int(seconds))}

    @app.get("/api/camera/frame.jpg")
    def camera_frame():
        jpeg = camera.capture_jpeg()
        if jpeg is None:
            raise HTTPException(status_code=404, detail="Camera frame unavailable")
        return Response(content=jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @app.get("/api/camera/snapshots/{snapshot_id}.jpg")
    def camera_snapshot_image(snapshot_id: str):
        jpeg = camera.get_snapshot_image(snapshot_id)
        if jpeg is None:
            raise HTTPException(status_code=404, detail="Snapshot not found")
        return Response(content=jpeg, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=3600"})

    @app.get("/api/overview")
    def farm_overview(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return overview_snapshot(storage, runtime.hardware.snapshot(), weather.snapshot(), utc_now())

    @app.get("/api/plot")
    def plot(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return storage.get_plot()

    @app.put("/api/plot")
    def update_plot(config: PlotConfig):
        if config.latitude is not None and not indian_region(config.latitude, config.longitude):
            raise HTTPException(422, "Choose a location within India's geographic bounds")
        return storage.update_plot(config)

    @app.patch("/api/plot")
    def update_plot_details(fields: dict):
        if "latitude" in fields or "longitude" in fields:
            raise HTTPException(422, "Use the weather location endpoint to update coordinates")
        try:
            return storage.update_plot_fields(fields)
        except ValidationError as error:
            raise HTTPException(422, error.errors(include_context=False, include_url=False, include_input=False)) from None

    @app.get("/api/weather")
    def weather_status(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return weather.snapshot()

    @app.put("/api/weather/location")
    def weather_location(location: WeatherLocation):
        storage.update_plot_fields(location.model_dump())
        weather.refresh()
        return weather.snapshot()

    @app.post("/api/weather/refresh")
    def refresh_forecast():
        weather.refresh(force=True)
        return weather.snapshot()

    @app.get("/api/twin")
    def twin_status(response: Response):
        response.headers["Cache-Control"] = "no-store"
        now = utc_now()
        plot, samples, hourly = storage.get_twin_inputs(now)
        result = build_twin(plot, samples[0] if samples else None, weather.snapshot(), now, history=samples, hourly=hourly)
        storage.save_twin_runs(result)
        return result

    @app.get("/api/simulator")
    def simulator(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return storage.get_simulator()

    @app.get("/api/simulator/runs/{run_id}")
    def simulation_run(run_id: int):
        run = storage.get_simulation_run(run_id)
        if run is None:
            raise HTTPException(404, "Simulation run not found")
        return run

    @app.put("/api/simulator")
    def update_simulator(config: SimulatorConfig):
        return storage.update_simulator(config)

    @app.get("/api/readings")
    def readings(response: Response, limit: int = Query(default=24, ge=1, le=500)):
        response.headers["Cache-Control"] = "no-store"
        return {"samples": storage.get_samples(limit)}

    @app.get("/api/irrigation")
    def irrigation_status(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return storage.get_irrigation_status()

    @app.get("/api/flow")
    def flow_status(response: Response, limit: int = Query(default=60, ge=1, le=200)):
        response.headers["Cache-Control"] = "no-store"
        return storage.get_flow_status(limit)

    @app.post("/api/irrigation/recalculate")
    def recalculate_irrigation():
        calculate_schedule()
        return storage.get_irrigation_status()

    @app.put("/api/irrigation/policy")
    def irrigation_policy(update: PolicyUpdate):
        try:
            return storage.update_irrigation_policy(update)
        except ValueError as error:
            raise HTTPException(409, str(error)) from None

    @app.post("/api/irrigation/commands")
    def irrigation_command(request: PumpCommand):
        try:
            return storage.pump_command(request)
        except ValueError as error:
            raise HTTPException(409, str(error)) from None

    @app.get("/hardware", include_in_schema=False)
    @app.get("/operations", include_in_schema=False)
    @app.get("/", include_in_schema=False)
    def frontend():
        index = STATIC_DIR / "index.html"
        if not index.is_file():
            raise HTTPException(status_code=503, detail="Build the React frontend first.")
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    if (STATIC_DIR / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    return app


# Standalone local API. The hardware entry point supplies its own runtime.
app = create_app(RuntimeStatus(mode="local"))
