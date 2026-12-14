from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Body, HTTPException, Request
from pydantic import BaseModel


router = APIRouter(prefix="/api/crawler", tags=["crawler"])


class CrawlRequest(BaseModel):
    mode: Literal["indexed", "live"] = "indexed"


def _db(request: Request) -> sqlite3.Connection:
    return request.app.state.db_connect(request.app.state.db_path)


def _read_robots(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


@router.get("/logs")
def crawl_logs(request: Request, limit: int = 2000, offset: int = 0) -> dict[str, Any]:
    limit = min(max(limit, 1), 10000)
    offset = max(offset, 0)
    with closing(_db(request)) as db:
        rows = db.execute(
            "SELECT id,batch_id,url,part_number,http_status,status,elapsed_ms,error_reason,crawled_at "
            "FROM crawl_logs ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset)
        ).fetchall()
    return {"items": [dict(row) for row in rows], "robots": _read_robots(request.app.state.robots_path)}


@router.post("/run")
def run_crawl(request: Request, body: CrawlRequest | None = Body(default=None)) -> dict[str, Any]:
    body = body or CrawlRequest()
    if not request.app.state.crawl_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="A crawler task is already running")
    run_collector = request.app.state.run_collector
    try:
        with closing(_db(request)) as db:
            before = int(db.execute("SELECT coalesce(max(id),0) FROM crawl_logs").fetchone()[0])
            try:
                imported = run_collector(db, body.mode)
            except PermissionError as exc:
                # The fetcher already wrote the robots audit. Return a clear blocked
                # result while retaining any actual log rows written by the pipeline.
                reason = str(exc)
                rows = db.execute(
                    "SELECT status,count(*) AS n FROM crawl_logs WHERE id>? GROUP BY status", (before,)
                ).fetchall()
                counts = {row["status"]: int(row["n"]) for row in rows}
                return {"mode": body.mode, "imported": 0, "success": counts.get("success", 0),
                        "failed": counts.get("failed", 0), "skipped": counts.get("skipped", 0),
                        "blocked": True, "reason": reason}
            except Exception as exc:
                raise HTTPException(status_code=502, detail=f"Crawl task failed: {type(exc).__name__}: {exc}") from exc
            rows = db.execute(
                "SELECT status,count(*) AS n FROM crawl_logs WHERE id>? GROUP BY status", (before,)
            ).fetchall()
            counts = {row["status"]: int(row["n"]) for row in rows}
            robots = _read_robots(request.app.state.robots_path)
            imported_count = (imported.get("imported", imported.get("devices", 0))
                              if isinstance(imported, dict) else len(imported))
            blocked = body.mode == "live" and robots is not None and robots.get("permitted") is False
            return {"mode": body.mode, "imported": imported_count, "success": counts.get("success", 0),
                    "failed": counts.get("failed", 0), "skipped": counts.get("skipped", 0),
                    "blocked": blocked, "robots": robots}
    finally:
        request.app.state.crawl_lock.release()
