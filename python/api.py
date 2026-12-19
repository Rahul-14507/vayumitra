from pathlib import Path

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from runtime_status import RuntimeStatus


STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(runtime: RuntimeStatus) -> FastAPI:
    app = FastAPI(title="Vayumitra", version="0.1.0")

    @app.get("/api/health")
    def health(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return {"status": "ready", "service": "vayumitra"}

    @app.get("/api/status")
    def status(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return runtime.snapshot()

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
