"""Database helpers for device specifications, crawl runs, and test records.

All timestamps are stored as ISO-8601 UTC strings.  The public helpers commit
their own changes, which keeps them convenient for scripts and API handlers.
"""

from __future__ import annotations

import csv
import json
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable, Mapping


DEFAULT_DB_PATH = Path(__file__).with_name("devices.db")
CORE_PARAMETERS = (
    "vds_max",
    "id_max",
    "pd_max",
    "vth_min",
    "vth_max",
    "rds_on_max",
    "ciss_typ",
    "qg_typ",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _json_value(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _same_numeric_value(old_value: Any, new_value: Any) -> bool:
    """Treat only machine-rounding-scale differences as the same value.

    SQLite stores REAL values as binary floats. A relative tolerance of 1e-15
    suppresses representational noise such as 0.018000000000000002 versus
    0.018, while ordinary source precision changes remain visible in history.
    """
    if old_value is None or new_value is None:
        return old_value is new_value
    try:
        old = Decimal(str(old_value))
        new = Decimal(str(new_value))
    except (InvalidOperation, ValueError):
        return old_value == new_value
    if old == new:
        return True
    if not old.is_finite() or not new.is_finite():
        return False
    scale = max(abs(old), abs(new))
    return abs(old - new) <= scale * Decimal("1e-15")


def initialize_schema(db: sqlite3.Connection) -> None:
    """Create the normalized schema when it is absent."""
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS devices (
            id INTEGER PRIMARY KEY,
            manufacturer TEXT NOT NULL,
            part_number TEXT NOT NULL,
            device_type TEXT,
            package TEXT,
            datasheet_url TEXT,
            datasheet_version TEXT,
            source_url TEXT,
            first_crawled_at TEXT NOT NULL,
            last_updated_at TEXT NOT NULL,
            UNIQUE (manufacturer, part_number)
        );

        CREATE TABLE IF NOT EXISTS device_parameters (
            id INTEGER PRIMARY KEY,
            device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
            param_name TEXT NOT NULL,
            value REAL,
            unit TEXT,
            raw_value TEXT,
            test_condition TEXT,
            source_url TEXT,
            updated_at TEXT NOT NULL,
            is_valid INTEGER NOT NULL DEFAULT 1 CHECK (is_valid IN (0, 1)),
            UNIQUE (device_id, param_name)
        );

        CREATE TABLE IF NOT EXISTS parameter_history (
            id INTEGER PRIMARY KEY,
            device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
            param_name TEXT NOT NULL,
            old_value REAL,
            new_value REAL,
            unit TEXT,
            old_unit TEXT,
            new_unit TEXT,
            changed_at TEXT NOT NULL,
            source_url TEXT
        );

        CREATE TABLE IF NOT EXISTS crawl_logs (
            id INTEGER PRIMARY KEY,
            batch_id TEXT,
            url TEXT NOT NULL,
            part_number TEXT,
            http_status INTEGER,
            status TEXT NOT NULL CHECK (status IN ('success', 'failed', 'skipped')),
            elapsed_ms REAL,
            error_reason TEXT,
            crawled_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS test_records (
            id INTEGER PRIMARY KEY,
            device_uid TEXT NOT NULL UNIQUE,
            device_type TEXT,
            device_model TEXT,
            part_id TEXT,
            cohort TEXT,
            is_aged INTEGER,
            features_json TEXT,
            test_conditions TEXT,
            vth_measured REAL,
            v_br_measured REAL,
            i_d_max_measured REAL,
            i_leak_vmax REAL,
            r_off_vmax REAL,
            matched_device_id INTEGER REFERENCES devices(id) ON DELETE SET NULL,
            check_status TEXT,
            deviation_summary TEXT,
            checked_at TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_device_parameters_name
            ON device_parameters(param_name);
        CREATE INDEX IF NOT EXISTS idx_crawl_logs_batch
            ON crawl_logs(batch_id);
        CREATE INDEX IF NOT EXISTS idx_test_records_model
            ON test_records(device_model);
        """
    )
    db.commit()


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection and ensure all tables exist."""
    db_path = Path(path) if path is not None and str(path) != ":memory:" else path
    if db_path is None:
        db_path = DEFAULT_DB_PATH
    if str(db_path) != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(db_path))
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    initialize_schema(db)
    return db


def upsert_device(
    db: sqlite3.Connection,
    device: Mapping[str, Any],
    parameters: Iterable[Mapping[str, Any]],
) -> int:
    """Insert/update a device and its parameters, recording value changes.

    ``device`` requires ``manufacturer`` and ``part_number``.  Parameters use
    ``param_name``, ``value``, ``unit``, ``raw_value``, ``test_condition`` and
    optional ``source_url`` / ``is_valid`` keys.
    """
    manufacturer = str(device["manufacturer"]).strip()
    part_number = str(device["part_number"]).strip()
    if not manufacturer or not part_number:
        raise ValueError("manufacturer and part_number must be non-empty")
    now = _now()
    db.execute(
        """INSERT INTO devices (
               manufacturer, part_number, device_type, package, datasheet_url,
               datasheet_version, source_url, first_crawled_at, last_updated_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(manufacturer, part_number) DO UPDATE SET
               device_type = excluded.device_type,
               package = excluded.package,
               datasheet_url = excluded.datasheet_url,
               datasheet_version = excluded.datasheet_version,
               source_url = excluded.source_url,
               last_updated_at = excluded.last_updated_at""",
        (
            manufacturer,
            part_number,
            device.get("device_type"),
            device.get("package"),
            device.get("datasheet_url"),
            device.get("datasheet_version"),
            device.get("source_url"),
            device.get("first_crawled_at") or now,
            now,
        ),
    )
    row = db.execute(
        "SELECT id FROM devices WHERE manufacturer = ? AND part_number = ?",
        (manufacturer, part_number),
    ).fetchone()
    assert row is not None
    device_id = int(row["id"])

    for parameter in parameters:
        name = str(parameter["param_name"]).strip()
        if not name:
            raise ValueError("param_name must be non-empty")
        old = db.execute(
            "SELECT value, unit FROM device_parameters WHERE device_id = ? AND param_name = ?",
            (device_id, name),
        ).fetchone()
        value = parameter.get("value")
        unit = parameter.get("unit")
        source_url = parameter.get("source_url") or device.get("source_url")
        if old is not None and (not _same_numeric_value(old["value"], value) or old["unit"] != unit):
            db.execute(
                """INSERT INTO parameter_history
                   (device_id, param_name, old_value, new_value, unit, old_unit,
                    new_unit, changed_at, source_url)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    device_id,
                    name,
                    old["value"],
                    value,
                    unit,
                    old["unit"],
                    unit,
                    now,
                    source_url,
                ),
            )
        db.execute(
            """INSERT INTO device_parameters
               (device_id, param_name, value, unit, raw_value, test_condition,
                source_url, updated_at, is_valid)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(device_id, param_name) DO UPDATE SET
                   value = excluded.value,
                   unit = excluded.unit,
                   raw_value = excluded.raw_value,
                   test_condition = excluded.test_condition,
                   source_url = excluded.source_url,
                   updated_at = excluded.updated_at,
                   is_valid = excluded.is_valid""",
            (
                device_id,
                name,
                value,
                unit,
                parameter.get("raw_value"),
                parameter.get("test_condition"),
                source_url,
                now,
                int(bool(parameter.get("is_valid", True))),
            ),
        )
    db.commit()
    return device_id


def log_crawl(db: sqlite3.Connection, **kwargs: Any) -> int:
    """Append one crawl attempt and return its row id."""
    allowed_statuses = {"success", "failed", "skipped"}
    status = kwargs.get("status", "failed")
    if status not in allowed_statuses:
        raise ValueError(f"status must be one of {sorted(allowed_statuses)}")
    cursor = db.execute(
        """INSERT INTO crawl_logs
           (batch_id, url, part_number, http_status, status, elapsed_ms,
            error_reason, crawled_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            kwargs.get("batch_id"),
            kwargs["url"],
            kwargs.get("part_number"),
            kwargs.get("http_status"),
            status,
            kwargs.get("elapsed_ms"),
            kwargs.get("error_reason"),
            kwargs.get("crawled_at") or _now(),
        ),
    )
    db.commit()
    return int(cursor.lastrowid)


def upsert_test_record(db: sqlite3.Connection, record: Mapping[str, Any]) -> int:
    """Insert or update one measured device record, keyed by ``device_uid``."""
    if not record.get("device_uid"):
        raise ValueError("device_uid must be non-empty")
    fields = (
        "device_uid",
        "device_type",
        "device_model",
        "part_id",
        "cohort",
        "is_aged",
        "features_json",
        "test_conditions",
        "vth_measured",
        "v_br_measured",
        "i_d_max_measured",
        "i_leak_vmax",
        "r_off_vmax",
        "matched_device_id",
        "check_status",
        "deviation_summary",
        "checked_at",
    )
    values = {field: record.get(field) for field in fields}
    for field in ("features_json", "test_conditions", "deviation_summary"):
        values[field] = _json_value(values[field])
    if values["is_aged"] is not None:
        values["is_aged"] = int(bool(values["is_aged"]))
    update_fields = ", ".join(
        f"{field} = excluded.{field}" for field in fields if field != "device_uid"
    )
    placeholders = ", ".join("?" for _ in fields)
    db.execute(
        f"""INSERT INTO test_records ({', '.join(fields)}) VALUES ({placeholders})
            ON CONFLICT(device_uid) DO UPDATE SET {update_fields}""",
        tuple(values[field] for field in fields),
    )
    row = db.execute(
        "SELECT id FROM test_records WHERE device_uid = ?", (record["device_uid"],)
    ).fetchone()
    db.commit()
    assert row is not None
    return int(row["id"])


def _write_csv(path: Path, columns: list[str], rows: Iterable[sqlite3.Row]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(dict(row))


def export_csv(db: sqlite3.Connection, directory: str | Path) -> dict[str, Path]:
    """Export clean wide device data, parameter long table, and crawl logs."""
    output_dir = Path(directory)
    output_dir.mkdir(parents=True, exist_ok=True)
    device_rows = db.execute("SELECT * FROM devices ORDER BY id").fetchall()
    parameter_rows = db.execute(
        """SELECT d.manufacturer, d.part_number, p.param_name, p.value, p.unit,
                  p.raw_value, p.test_condition, p.source_url, p.updated_at,
                  p.is_valid
           FROM device_parameters AS p JOIN devices AS d ON d.id = p.device_id
           ORDER BY d.id, p.param_name"""
    ).fetchall()
    params_by_device: dict[int, dict[str, Any]] = {}
    for row in db.execute(
        "SELECT device_id, param_name, value FROM device_parameters"
    ).fetchall():
        params_by_device.setdefault(int(row["device_id"]), {})[row["param_name"]] = row["value"]
    wide_rows = []
    for device in device_rows:
        row_data = dict(device)
        row_data.update({name: None for name in CORE_PARAMETERS})
        row_data.update(params_by_device.get(int(device["id"]), {}))
        wide_rows.append(row_data)
    device_columns = [
        "id", "manufacturer", "part_number", "device_type", "package",
        "datasheet_url", "datasheet_version", "source_url", "first_crawled_at",
        "last_updated_at", *CORE_PARAMETERS,
    ]
    parameter_columns = [
        "manufacturer", "part_number", "param_name", "value", "unit",
        "raw_value", "test_condition", "source_url", "updated_at", "is_valid",
    ]
    log_columns = [
        "id", "batch_id", "url", "part_number", "http_status", "status",
        "elapsed_ms", "error_reason", "crawled_at",
    ]
    outputs = {
        "devices_cleaned": output_dir / "devices_cleaned.csv",
        "device_parameters": output_dir / "device_parameters.csv",
        "crawl_logs": output_dir / "crawl_logs.csv",
    }
    with outputs["devices_cleaned"].open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=device_columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(wide_rows)
    _write_csv(outputs["device_parameters"], parameter_columns, parameter_rows)
    _write_csv(
        outputs["crawl_logs"],
        log_columns,
        db.execute("SELECT * FROM crawl_logs ORDER BY id").fetchall(),
    )
    return outputs
