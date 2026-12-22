import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from runtime_status import RuntimeStatus
from models import PlotConfig, SimulatorConfig, WeatherLocation
from simulator import SAMPLE_INTERVAL_SECONDS
from storage import Storage
from weather import WeatherService, indian_region, utc_now
from twin import build_twin


STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(runtime: RuntimeStatus, storage: Storage | None = None) -> FastAPI:
    storage = storage or Storage.default()
    weather = WeatherService(storage)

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

        tasks = [asyncio.create_task(collect()), asyncio.create_task(refresh_weather())]
        try:
            yield
        finally:
            stop.set()
            await asyncio.gather(*tasks)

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

    @app.get("/hardware", include_in_schema=False)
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
