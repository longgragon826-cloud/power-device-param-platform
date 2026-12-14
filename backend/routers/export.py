from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

router = APIRouter(prefix="/api/export", tags=["export"])


def _download(request: Request, name: str) -> FileResponse:
    path = Path(request.app.state.export_dir) / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Export file is not available")
    return FileResponse(path, media_type="text/csv; charset=utf-8", filename=name)


@router.get("/devices.csv")
def devices_csv(request: Request):
    return _download(request, "devices_cleaned.csv")


@router.get("/parameters.csv")
def parameters_csv(request: Request):
    return _download(request, "device_parameters.csv")


@router.get("/nasa-check.csv")
def nasa_check_csv(request: Request):
    return _download(request, "nasa_parameter_check.csv")


@router.get("/crawl-logs.csv")
def crawl_logs_csv(request: Request):
    return _download(request, "crawl_logs.csv")

