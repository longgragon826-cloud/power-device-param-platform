from __future__ import annotations

from pathlib import Path
from threading import Lock
from typing import Callable

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from database.db_manager import DEFAULT_DB_PATH, connect
from crawler.pipeline import collect
from .routers import analysis, crawler, devices, export

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def create_app(
    db_path: str | Path | None = None,
    export_dir: str | Path | None = None,
    metrics_path: str | Path | None = None,
    robots_path: str | Path | None = None,
    run_collector: Callable | None = None,
    curve_loader: dict | None = None,
    config_path: str | Path | None = None,
    frontend_dir: str | Path | None = None,
) -> FastAPI:
    app = FastAPI(title="射频电源智能故障诊断平台 API", version="1.0.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173", "http://127.0.0.1:5173",
            "http://localhost:4173", "http://127.0.0.1:4173",
            "http://localhost:8018", "http://127.0.0.1:8018",
        ], allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["*"],
    )
    app.state.project_root = PROJECT_ROOT
    app.state.db_path = Path(db_path) if db_path is not None and str(db_path) != ":memory:" else (db_path or DEFAULT_DB_PATH)
    app.state.db_connect = connect
    app.state.export_dir = Path(export_dir) if export_dir is not None else PROJECT_ROOT / "crawler_data" / "processed"
    app.state.metrics_path = Path(metrics_path) if metrics_path is not None else PROJECT_ROOT / "results" / "metrics.json"
    app.state.robots_path = Path(robots_path) if robots_path is not None else PROJECT_ROOT / "logs" / "robots_audit.json"
    app.state.run_collector = run_collector or collect
    app.state.crawl_lock = Lock()
    app.state.curve_loader = curve_loader
    app.state.config_path = Path(config_path) if config_path is not None else PROJECT_ROOT / "config.yaml"
    if frontend_dir is None:
        dist = PROJECT_ROOT / "frontend" / "dist"
        frontend = dist if (dist / "index.html").is_file() else PROJECT_ROOT / "frontend" / "static"
    else:
        frontend = Path(frontend_dir)
    app.state.frontend_dir = frontend

    app.include_router(devices.router)
    app.include_router(crawler.router)
    app.include_router(analysis.router)
    app.include_router(export.router)

    @app.get("/api/health", tags=["system"])
    def health():
        return {"status": "ok", "service": "power-device-diagnostics", "version": app.version}

    if frontend.is_dir():
        app.mount("/", StaticFiles(directory=frontend, html=True, check_dir=True), name="frontend")
    else:
        @app.get("/", include_in_schema=False)
        def frontend_unavailable():
            return JSONResponse(status_code=503, content={"detail": "Frontend build not found"})

    return app


app = create_app()
