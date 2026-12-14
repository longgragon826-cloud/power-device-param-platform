"""Reconcile the SQLite catalog, source extracts, and NASA curve inventory."""
from collections import Counter
from contextlib import closing
import json
import math
from pathlib import Path

import yaml

from crawler.cleaner import UNITS, clean_parameters
from crawler.parser import parse_page
from database.db_manager import connect
from src.data.load_igbt import load_all_devices

ROOT = Path(__file__).resolve().parents[1]


def audit(db):
    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchall():
        raise ValueError("SQLite integrity failure")
    counts = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("devices", "device_parameters", "parameter_history", "crawl_logs", "test_records")}
    n = counts["devices"]
    if not n:
        raise ValueError("empty device catalog")
    stats = {}
    for name, unit in UNITS.items():
        rows = db.execute("SELECT * FROM device_parameters WHERE param_name=?", (name,)).fetchall()
        present = sum(r["value"] is not None for r in rows)
        valid = sum(bool(r["is_valid"] and r["unit"] == unit and r["raw_value"] and r["source_url"]
                         and r["value"] is not None and math.isfinite(r["value"])
                         and (name.startswith("vth_") or r["value"] > 0)) for r in rows)
        stats[name] = dict(present=present, missing=n-present, valid=valid,
                           completeness=present/n, missing_rate=(n-present)/n, pass_rate=valid/n)
    inverted = db.execute("""SELECT count(*) FROM device_parameters a JOIN device_parameters b
        ON a.device_id=b.device_id WHERE a.param_name='vth_min' AND b.param_name='vth_max'
        AND a.value>b.value""").fetchone()[0]
    if inverted:
        raise ValueError("inverted threshold bounds")
    reconciled = 0
    for d in db.execute("SELECT * FROM devices"):
        path = ROOT / "crawler_data/raw" / (d["part_number"] + ".indexed.json")
        if not path.exists():
            continue
        dev, raw = parse_page(json.loads(path.read_text(encoding="utf8")), d["source_url"])
        if any(dev[key] != d[key] for key in dev):
            raise ValueError(f"metadata differs from indexed snapshot: {path}")
        for p in clean_parameters(raw):
            row = db.execute("SELECT * FROM device_parameters WHERE device_id=? AND param_name=?",
                             (d["id"], p["param_name"])).fetchone()
            if not row or any(row[key] != p[key] for key in p):
                raise ValueError(f"parameter differs from indexed snapshot: {path}")
            reconciled += 1
    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf8"))
    records, inventory = load_all_devices(config["paths"]["nasa_igbt_root"],
                                          config["task2"]["expected_points_per_csv"], ROOT)
    nasa = {r["device_uid"]: r for r in db.execute("SELECT * FROM test_records")}
    if len(records) != len(nasa) or len(nasa) != 45:
        raise ValueError("unexpected NASA count")
    for r in records:
        stored = nasa[r.device_uid]
        if any(stored[k] != getattr(r, k) for k in ("device_type", "device_model", "part_id", "cohort", "is_aged")):
            raise ValueError(r.device_uid)
        if json.loads(stored["test_conditions"])["vth_current_a"] != config["task2"]["vth_current_a"]:
            raise ValueError("Vth condition mismatch")
    return dict(counts=counts, parameters=stats, inverted_thresholds=inverted,
                indexed_parameters_reconciled=reconciled,
                datasheet_links=db.execute("SELECT count(datasheet_url) FROM devices").fetchone()[0],
                document_dates=db.execute("SELECT count(datasheet_version) FROM devices").fetchone()[0],
                inventory=inventory, models=Counter(r.device_model for r in records),
                status=Counter(r["check_status"] for r in nasa.values()),
                reasons=Counter(json.loads(r["deviation_summary"])["reason"] for r in nasa.values()))


if __name__ == "__main__":
    with closing(connect()) as connection:
        report = audit(connection)
    data = json.dumps(report, indent=2)
    print(data)
    (ROOT / "logs/quality.json").write_text(data, encoding="utf8")

