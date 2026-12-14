"""Link measured NASA device features to an exact official device record.

The analysis deliberately leaves measurements unverifiable when the model or
test conditions cannot be substantiated by the captured manufacturer page.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import yaml

from database.db_manager import connect, upsert_test_record

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = PROJECT_ROOT / "database" / "devices.db"
DEFAULT_FEATURES = PROJECT_ROOT / "results" / "device_features.csv"
DEFAULT_CONFIG = PROJECT_ROOT / "config.yaml"
DEFAULT_EXPORT = PROJECT_ROOT / "crawler_data" / "processed" / "nasa_parameter_check.csv"

MEASURED_ALIASES = {
    "vth": ("vth_measured", "vth", "V_GE_th"),
    "v_br": ("v_br_measured", "v_br", "V_BR"),
    "i_d_max": ("i_d_max_measured", "i_d_max", "I_D_max"),
    "i_leak_vmax": ("i_leak_vmax", "I_leak_vmax"),
    "r_off_vmax": ("r_off_vmax", "R_off_vmax"),
}


def normalize_part_number(value: Any) -> str:
    """Normalize only case and whitespace, preserving all model characters."""
    return str(value or "").strip().upper()


def _connection(db: Any) -> tuple[sqlite3.Connection, bool]:
    if isinstance(db, sqlite3.Connection) or hasattr(db, "execute"):
        return db, False
    return connect(db), True


def _query(db, sql, args):
    cursor = db.execute(sql, args)
    fields = [column[0] for column in cursor.description]
    return [dict(zip(fields, row)) for row in cursor]


def _parameter_rows(db, device_id):
    rows = _query(db, "SELECT * FROM device_parameters WHERE device_id=?", (device_id,))
    return {row["param_name"]: row for row in rows}


def _conditions_comparable_strict(
    param_name: str, official_condition: Any, test_conditions: Mapping[str, Any]
) -> bool:
    """Accept only an exact full-string condition from a named input field."""
    if not isinstance(official_condition, str) or official_condition.strip().upper() in {"", "-", "N/A", "—"}:
        return False
    keys = {
        "vth": ("vth_test_condition",),
        "vds_max": ("v_br_test_condition", "vds_test_condition"),
        "rds_on_max": ("rds_on_test_condition",),
        "id_max": ("id_max_test_condition",),
        "pd_max": ("pd_max_test_condition",),
        "ciss_typ": ("ciss_test_condition",),
        "qg_typ": ("qg_test_condition",),
    }.get(param_name, ())
    return any(
        isinstance(test_conditions.get(key), str)
        and test_conditions[key] == official_condition
        for key in keys
    )


def _measurement(measured_params: Mapping[str, Any], name: str) -> float | None:
    keys = MEASURED_ALIASES.get(name, (name,))
    for key in keys:
        if key in measured_params and measured_params[key] not in (None, ""):
            try:
                value = float(measured_params[key])
                return value if math.isfinite(value) else None
            except (TypeError, ValueError):
                return None
    return None


def evaluate_measurement(
    db: Any,
    part_number: str,
    measured_params: Mapping[str, Any],
    test_conditions: Mapping[str, Any],
    *,
    simulated_demo: bool = False,
) -> dict[str, Any]:
    """Check one measurement against an exact official model in SQLite.

    ``simulated_demo=True`` is reserved for the labelled demo example. It
    labels the output without changing any comparison rules.
    """
    conn, own_connection = _connection(db)
    try:
        matches = _query(conn, "SELECT * FROM devices WHERE upper(trim(part_number))=?",
                         (normalize_part_number(part_number),))
        if len(matches) != 1:
            reason = "ambiguous_official_model" if len(matches) > 1 else "model_not_in_database"
            return {
                "part_number": part_number,
                "status": "unverifiable",
                "reason": reason,
                "checks": {},
                "message": "No unique exact official model match exists in the captured database.",
            }

        device = matches[0]
        measured_type = str(measured_params.get("device_type", test_conditions.get("device_type", ""))).strip().upper()
        official_type = str(device.get("device_type", "")).strip().upper()
        if not measured_type or not official_type or measured_type != official_type:
            return {
                "part_number": part_number,
                "matched_device_id": device.get("id"),
                "status": "unverifiable",
                "reason": "device_type_or_model_mismatch",
                "checks": {},
                "message": f"Device type mismatch: measured {measured_type}, official {official_type}.",
            }

        parameters = _parameter_rows(conn, int(device["id"]))
        checks: dict[str, Any] = {}
        inconclusive: list[str] = []
        out_of_range: list[str] = []

        # V_BR is a measured breakdown value. It remains a separate check from
        # the V_DS(max) rating and is abnormal only when it is below that rating.
        v_br = _measurement(measured_params, "v_br")
        rating = parameters.get("vds_max")
        if v_br is not None and rating and rating.get("value") is not None:
            if (not rating.get("is_valid") or rating["unit"] != "V"
                    or not math.isfinite(float(rating["value"])) or rating["value"] <= 0):
                inconclusive.append("v_br_vs_vds_max")
            elif not _conditions_comparable_strict("vds_max", rating.get("test_condition"), test_conditions):
                inconclusive.append("v_br_vs_vds_max")
            else:
                maximum = float(rating["value"])
                passed = v_br >= maximum
                checks["v_br_vs_vds_max"] = {
                    "measured_v_br_v": v_br,
                    "rated_vds_max_v": maximum,
                    "deviation_v": round(max(0.0, maximum - v_br), 12),
                    "passed": passed,
                    "deviation_percent": (maximum - v_br) / maximum * 100 if not passed and maximum else 0.0,
                    "note": "V_BR and V_DS(max) are distinct quantities.",
                }
                if not passed:
                    out_of_range.append("v_br_vs_vds_max")

        vth = _measurement(measured_params, "vth")
        if vth is not None:
            lower = parameters.get("vth_min")
            upper = parameters.get("vth_max")
            both_valid = all(
                p is not None
                and p.get("value") is not None
                and p.get("is_valid") == 1 and p["unit"] == "V"
                and math.isfinite(float(p["value"]))
                for p in (lower, upper)
            )
            if not both_valid or lower["value"] > upper["value"]:
                inconclusive.append("vth")
            elif not all(
                _conditions_comparable_strict("vth", p.get("test_condition"), test_conditions)
                for p in (lower, upper)
            ):
                inconclusive.append("vth")
            else:
                minimum, maximum = float(lower["value"]), float(upper["value"])
                passed = minimum <= vth <= maximum
                limit = min(max(vth, minimum), maximum)
                checks["vth"] = {
                    "measured_v": vth,
                    "reference_min_v": minimum,
                    "reference_max_v": maximum,
                    "passed": passed,
                    "deviation_v": round(abs(vth - limit), 12),
                    "deviation_percent": abs(vth - limit) / abs(limit) * 100 if limit else (0.0 if passed else None),
                    "test_condition": lower["test_condition"],
                    "note": "参数超限建议复核，不等于确定故障。" if not passed else "Within the official reference range.",
                }
                if not passed:
                    out_of_range.append("vth")

        if simulated_demo and checks:
            status = "warning" if out_of_range else "checked"
            reason = "simulated_demo"
            message = "模拟测试输入（simulated_demo）。参数超限建议复核，不等于确定故障。"
        elif out_of_range:
            status, reason = "warning", "parameter_out_of_range"
            message = "参数超限建议复核，不等于确定故障。"
        elif inconclusive and not checks:
            status, reason = "unverifiable", "test_condition_not_comparable"
            message = "Official model matched, but the measurement conditions cannot be verified as comparable."
        elif inconclusive:
            status, reason = "partially_checked", "test_condition_not_comparable"
            message = "Some measurements could not be checked because conditions were not comparable."
        elif checks:
            status, reason = "checked", None
            message = "All comparable measurements are within the official reference values."
        else:
            status, reason = "unverifiable", "no_comparable_measurements"
            message = "No comparable measured parameter was supplied."

        return {
            "part_number": part_number,
            "matched_device_id": device.get("id"),
            "status": status,
            "reason": reason,
            "checks": checks,
            "inconclusive_parameters": inconclusive,
            "out_of_range_parameters": out_of_range,
            "message": message,
        }
    finally:
        if own_connection:
            conn.close()


def _load_conditions(config_path: str | Path) -> dict[str, Any]:
    with Path(config_path).open("r", encoding="utf-8") as file:
        config = yaml.safe_load(file) or {}
    return {
        "vth_current_a": (config.get("task2") or {}).get("vth_current_a"),
        "vth_valid_range": (config.get("task2") or {}).get("vth_valid_range"),
        "source_config": str(config_path),
    }


def import_nasa_records(
    db: Any,
    features_csv: str | Path = DEFAULT_FEATURES,
    config_path: str | Path = DEFAULT_CONFIG,
    export_csv: str | Path = DEFAULT_EXPORT,
) -> dict[str, Any]:
    """UPSERT all per-device feature rows and export their match outcomes."""
    conn, own_connection = _connection(db)
    common_conditions = _load_conditions(config_path)
    processed: list[dict[str, Any]] = []
    try:
        with Path(features_csv).open("r", encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            required = {"device_uid", "device_type", "device_model", "part_id", "cohort", "is_aged"}
            missing = required.difference(reader.fieldnames or ())
            if missing:
                raise ValueError(f"device_features.csv missing columns: {sorted(missing)}")
            for raw in reader:
                measured = {
                    "device_type": raw.get("device_type"),
                    "vth_measured": raw.get("V_GE_th"),
                    "v_br_measured": raw.get("V_BR"),
                    "i_d_max_measured": raw.get("I_D_max"),
                    "i_leak_vmax": raw.get("I_leak_vmax"),
                    "r_off_vmax": raw.get("R_off_vmax"),
                }
                result = evaluate_measurement(conn, raw.get("device_model", ""), measured, common_conditions)
                values = {
                    "device_uid": raw.get("device_uid"),
                    "device_type": raw.get("device_type"),
                    "device_model": raw.get("device_model"),
                    "part_id": raw.get("part_id"),
                    "cohort": raw.get("cohort"),
                    "is_aged": int(float(raw.get("is_aged") or 0)),
                    "features_json": raw,
                    "test_conditions": common_conditions,
                    "vth_measured": _number(raw.get("V_GE_th")),
                    "v_br_measured": _number(raw.get("V_BR")),
                    "i_d_max_measured": _number(raw.get("I_D_max")),
                    "i_leak_vmax": _number(raw.get("I_leak_vmax")),
                    "r_off_vmax": _number(raw.get("R_off_vmax")),
                    "matched_device_id": result.get("matched_device_id"),
                    "check_status": result.get("status"),
                    "deviation_summary": result,
                    "checked_at": datetime.now(timezone.utc).isoformat(),
                }
                upsert_test_record(conn, values)
                processed.append({**values, "result": result})
        conn.commit()
    finally:
        if own_connection:
            conn.close()

    target = Path(export_csv)
    target.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "device_uid", "device_type", "device_model", "part_id", "cohort", "is_aged",
        "vth_measured", "v_br_measured", "i_d_max_measured", "i_leak_vmax", "r_off_vmax",
        "matched_device_id", "check_status", "deviation_summary", "test_conditions",
    ]
    with target.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for item in processed:
            row = {key: item.get(key) for key in fields}
            for key in ("deviation_summary", "test_conditions"):
                row[key] = json.dumps(row[key], ensure_ascii=False, sort_keys=True)
            writer.writerow(row)

    reasons: dict[str, int] = {}
    for item in processed:
        result = item["result"]
        key = result.get("reason") or result["status"]
        reasons[key] = reasons.get(key, 0) + 1
    return {
        "records": len(processed),
        "verified": sum(p["result"]["status"] in {"checked", "warning", "partially_checked"} for p in processed),
        "unverifiable": sum(p["result"]["status"] == "unverifiable" for p in processed),
        "reasons": reasons,
        "export_csv": str(target),
    }


def _number(value: Any) -> float | None:
    try:
        result = float(value) if value not in (None, "") else None
        return result if result is not None and math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def simulated_demo(db: Any) -> dict[str, Any]:
    """Run the requested clearly marked TK20A25D Vth demo."""
    return evaluate_measurement(
        db,
        "TK20A25D",
        {"device_type": "MOSFET", "vth_measured": 3.8},
        {"vth_test_condition": "VDS = 10 V, ID = 1 mA, Ta = 25 \u00b0C"},
        simulated_demo=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Import and check NASA device feature records.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--features", type=Path, default=DEFAULT_FEATURES)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--export", type=Path, default=DEFAULT_EXPORT)
    args = parser.parse_args()

    with connect(args.db) as db:
        summary = import_nasa_records(db, args.features, args.config, args.export)
        demo = simulated_demo(db)
    demo_path = PROJECT_ROOT / "logs" / "simulated_demo.json"
    demo_path.parent.mkdir(parents=True, exist_ok=True)
    demo_path.write_text(json.dumps(demo, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"nasa": summary, "simulated_demo": demo}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
