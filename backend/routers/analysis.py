from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from analysis.parameter_check import evaluate_measurement
from src.data.load_igbt import load_all_devices

router = APIRouter(prefix="/api/analysis", tags=["analysis"])


class ParameterCheckRequest(BaseModel):
    part_number: str = Field(min_length=1)
    measured_params: dict[str, Any] = Field(default_factory=dict)
    test_conditions: dict[str, Any] = Field(default_factory=dict)
    simulated_demo: bool = False


def _db(request: Request) -> sqlite3.Connection:
    return request.app.state.db_connect(request.app.state.db_path)


@router.get("/overview")
def overview(request: Request) -> dict[str, Any]:
    try:
        metrics = json.loads(request.app.state.metrics_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=503, detail=f"Metrics are unavailable: {exc}") from exc
    return {key: metrics[key] for key in ("task1", "task2", "task3", "task4") if key in metrics}


@router.get("/test-records")
def test_records(request: Request, limit: int = 100, offset: int = 0) -> dict[str, Any]:
    limit = min(max(limit, 1), 500)
    offset = max(offset, 0)
    with closing(_db(request)) as db:
        total = int(db.execute("SELECT count(*) FROM test_records").fetchone()[0])
        rows = db.execute("SELECT * FROM test_records ORDER BY device_uid LIMIT ? OFFSET ?",
                          (limit, offset)).fetchall()
        aggregate = db.execute("SELECT check_status,count(*) AS n FROM test_records GROUP BY check_status").fetchall()
        reason_rows = db.execute("SELECT deviation_summary FROM test_records").fetchall()
    items = []
    reasons: dict[str, int] = {}
    for row in rows:
        item = dict(row)
        for key in ("features_json", "test_conditions", "deviation_summary"):
            try:
                item[key] = json.loads(item[key]) if item[key] else None
            except (TypeError, json.JSONDecodeError):
                item[key] = None
        items.append(item)
    for row in reason_rows:
        try:
            detail = json.loads(row["deviation_summary"] or "{}")
        except (TypeError, json.JSONDecodeError):
            detail = {}
        reason = detail.get("reason") or detail.get("status") or "unspecified"
        reasons[reason] = reasons.get(reason, 0) + 1
    statuses = {row["check_status"] or "unknown": int(row["n"]) for row in aggregate}
    return {"items": items, "total": total,
            "summary": {"total": total, "statuses": statuses, "reasons": reasons,
                        "unverifiable": statuses.get("unverifiable", 0)}}


@router.get("/test-records/{device_uid}/curves")
def test_record_curves(device_uid: str, request: Request) -> dict[str, Any]:
    with closing(_db(request)) as db:
        row = db.execute("SELECT * FROM test_records WHERE device_uid=?", (device_uid,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Test record not found")
    record = dict(row)
    if request.app.state.curve_loader is None:
        cfg = yaml.safe_load(request.app.state.config_path.read_text(encoding="utf-8")) or {}
        nasa_root = cfg.get("paths", {}).get("nasa_igbt_root")
        expected = cfg.get("task2", {}).get("expected_points_per_csv", 200)
        if not nasa_root:
            raise HTTPException(status_code=503, detail="NASA curve path is not configured")
        try:
            loaded, _ = load_all_devices(nasa_root, expected_points=expected, project_root=request.app.state.project_root)
            request.app.state.curve_loader = {item.device_uid: item for item in loaded}
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"NASA curves are unavailable: {exc}") from exc
    curve = request.app.state.curve_loader.get(device_uid)
    if curve is None:
        raise HTTPException(status_code=404, detail="Curve files for this test record were not found")
    try:
        features = json.loads(record["features_json"] or "{}")
        deviation = json.loads(record["deviation_summary"] or "{}")
    except json.JSONDecodeError:
        features, deviation = {}, {}
    return {
        "device_uid": device_uid,
        "device_type": record["device_type"],
        "device_model": record["device_model"],
        "check_status": record["check_status"],
        "deviation_summary": deviation,
        "test_conditions": json.loads(record["test_conditions"] or "{}"),
        "turn_on": curve.turn_on[["V", "I"]].values.tolist(),
        "leakage": curve.leakage[["V", "I"]].values.tolist(),
        "breakdown": curve.breakdown[["V", "I"]].values.tolist(),
        "features": features,
    }


@router.post("/parameter-check")
def parameter_check(body: ParameterCheckRequest, request: Request) -> dict[str, Any]:
    with closing(_db(request)) as db:
        result = evaluate_measurement(db, body.part_number, body.measured_params,
                                      body.test_conditions, simulated_demo=body.simulated_demo)
    result["simulated_demo"] = body.simulated_demo
    return result
