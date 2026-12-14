from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from database.db_manager import CORE_PARAMETERS

router = APIRouter(prefix="/api/devices", tags=["devices"])


def _db(request: Request) -> sqlite3.Connection:
    return request.app.state.db_connect(request.app.state.db_path)


def _robots(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


@router.get("/summary")
def summary(request: Request) -> dict[str, Any]:
    with closing(_db(request)) as db:
        device_count = int(db.execute("SELECT count(*) FROM devices").fetchone()[0])
        parameter_count = int(db.execute("SELECT count(*) FROM device_parameters").fetchone()[0])
        placeholders = ",".join("?" for _ in CORE_PARAMETERS)
        valid_count = int(db.execute(
            f"SELECT count(*) FROM device_parameters WHERE param_name IN ({placeholders}) AND value IS NOT NULL AND is_valid=1",
            CORE_PARAMETERS,
        ).fetchone()[0])
        totals = {row["status"]: int(row["n"]) for row in db.execute(
            "SELECT status, count(*) AS n FROM crawl_logs GROUP BY status"
        )}
    return {
        "device_count": device_count,
        "parameter_count": parameter_count,
        "completeness": valid_count / (device_count * len(CORE_PARAMETERS)) if device_count else 0.0,
        "logs": {key: totals.get(key, 0) for key in ("success", "failed", "skipped")}
                | {"total": sum(totals.values())},
        "robots": _robots(request.app.state.robots_path),
    }


@router.get("")
def list_devices(
    request: Request,
    keyword: str | None = None,
    package: str | None = None,
    vds_min: float | None = None,
    vds_max: float | None = None,
    sort_by: str = "part_number",
    order: str = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
) -> dict[str, Any]:
    sortable = {
        "part_number": "d.part_number", "manufacturer": "d.manufacturer",
        "package": "d.package", "vds_max": "vds_max", "id_max": "id_max",
        "pd_max": "pd_max", "vth_min": "vth_min", "vth_max": "vth_max",
        "rds_on_max": "rds_on_max", "ciss_typ": "ciss_typ", "qg_typ": "qg_typ",
    }
    if sort_by not in sortable:
        raise HTTPException(status_code=400, detail="Unsupported sort_by field")
    direction = "DESC" if order.lower() == "desc" else "ASC"
    where = []
    args: list[Any] = []
    if keyword:
        where.append("(lower(d.part_number) LIKE ? OR lower(coalesce(d.package,'')) LIKE ? OR lower(d.manufacturer) LIKE ?)")
        pattern = f"%{keyword.strip().lower()}%"
        args.extend((pattern, pattern, pattern))
    if package:
        where.append("lower(d.package)=lower(?)")
        args.append(package.strip())
    if vds_min is not None:
        where.append("EXISTS (SELECT 1 FROM device_parameters pv WHERE pv.device_id=d.id "
                     "AND pv.param_name='vds_max' AND pv.value >= ?)")
        args.append(vds_min)
    if vds_max is not None:
        where.append("EXISTS (SELECT 1 FROM device_parameters pv WHERE pv.device_id=d.id "
                     "AND pv.param_name='vds_max' AND pv.value <= ?)")
        args.append(vds_max)
    clause = " WHERE " + " AND ".join(where) if where else ""
    pivots = ", ".join(
        f"MAX(CASE WHEN p.param_name='{name}' THEN p.value END) AS {name}"
        for name in CORE_PARAMETERS
    )
    sql = f"""SELECT d.id,d.manufacturer,d.part_number,d.device_type,d.package,
        d.datasheet_url,d.datasheet_version,d.source_url,d.first_crawled_at,d.last_updated_at,
        {pivots} FROM devices d LEFT JOIN device_parameters p ON p.device_id=d.id
        {clause} GROUP BY d.id"""
    with closing(_db(request)) as db:
        total = int(db.execute(f"SELECT count(*) FROM devices d{clause}", args).fetchone()[0])
        rows = db.execute(
            f"{sql} ORDER BY {sortable[sort_by]} {direction},d.part_number ASC LIMIT ? OFFSET ?",
            [*args, page_size, (page - 1) * page_size],
        ).fetchall()
    return {"items": [dict(row) for row in rows], "total": total, "page": page, "page_size": page_size}


@router.get("/{part_number}")
def device_detail(part_number: str, request: Request) -> dict[str, Any]:
    with closing(_db(request)) as db:
        rows = db.execute(
            "SELECT * FROM devices WHERE upper(trim(part_number))=upper(trim(?)) ORDER BY manufacturer",
            (part_number,),
        ).fetchall()
        if not rows:
            raise HTTPException(status_code=404, detail="Device not found")
        if len(rows) > 1:
            raise HTTPException(status_code=409, detail="Part number is ambiguous across manufacturers")
        device = dict(rows[0])
        params = [dict(row) for row in db.execute(
            "SELECT param_name,value,unit,raw_value,test_condition,source_url,updated_at,is_valid "
            "FROM device_parameters WHERE device_id=? ORDER BY param_name", (device["id"],)
        )]
        history = [dict(row) for row in db.execute(
            "SELECT param_name,old_value,new_value,unit,old_unit,new_unit,changed_at,source_url "
            "FROM parameter_history WHERE device_id=? ORDER BY changed_at,id", (device["id"],)
        )]
    return {"device": device, "parameters": params, "history": history}
