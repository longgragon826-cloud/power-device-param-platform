"""Integration tests for the Stage 2 HTTP API.

Every writable fixture uses a temporary SQLite database and temporary export
directory. NASA source curves and the existing Task 1–4 metrics are read-only
inputs from the project tree. The live crawler is injected as a local mock and
never opens a network connection.
"""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from bs4 import BeautifulSoup
from unittest.mock import Mock
import requests
from crawler import pipeline
from crawler.fetcher import Fetcher, ROBOTS as ROBOTS_URL
from fastapi.testclient import TestClient

from analysis.parameter_check import import_nasa_records
from backend.main import create_app
from crawler.cleaner import clean_parameters
from crawler.parser import parse_page
from database.db_manager import connect, export_csv, log_crawl, upsert_device


ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "crawler_data" / "raw"
FEATURES = ROOT / "results" / "device_features.csv"
METRICS = ROOT / "results" / "metrics.json"
CONFIG = ROOT / "config.yaml"
ROBOTS = ROOT / "logs" / "robots_audit.json"
VTH_CONDITION = "VDS = 10 V, ID = 1 mA, Ta = 25 °C"


def _load_official_records() -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
    result = []
    for path in sorted(RAW_DIR.glob("*.indexed.json")):
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        device, raw_parameters = parse_page(snapshot, snapshot["source_url"])
        result.append((device, clean_parameters(raw_parameters)))
    assert len(result) == 39, "The API test fixture expects the Stage 1 catalog snapshot."
    return result


@pytest.fixture()
def api(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "catalog.db"
    export_dir = tmp_path / "processed"

    db = connect(db_path)
    try:
        for device, parameters in _load_official_records():
            upsert_device(db, device, parameters)
            log_crawl(
                db,
                batch_id="api-test-seed",
                url=device["source_url"],
                part_number=device["part_number"],
                status="success",
            )

        # This condition was recovered from the TK20A25D English datasheet.
        # The vds_max condition below exists only in this isolated fixture to
        # exercise the V_BR boundary branch, whose product page has no condition.
        db.execute(
            "UPDATE device_parameters SET test_condition=? "
            "WHERE param_name='vds_max' AND device_id=("
            "SELECT id FROM devices WHERE part_number='TK20A25D')",
            ("ID = 10 mA, VGS = 0 V, Ta = 25 °C",),
        )
        import_nasa_records(
            db,
            FEATURES,
            CONFIG,
            export_dir / "nasa_parameter_check.csv",
        )
        export_csv(db, export_dir)
    finally:
        db.close()

    calls = []
    denied = requests.Response()
    denied.status_code = 403
    denied._content = b"Access Denied"

    def offline_fetcher(batch):
        client = Fetcher(batch, tmp_path)
        client.session.get = Mock(return_value=denied)
        calls.append(client.session.get)
        return client

    # Exercise the production pipeline. Redirect writable paths to the fixture.
    monkeypatch.setattr(pipeline, "Fetcher", offline_fetcher)
    monkeypatch.setattr(pipeline, "DATA", tmp_path)
    (tmp_path / "raw").mkdir()
    for snapshot in RAW_DIR.glob("*.indexed.json"):
        shutil.copyfile(snapshot, tmp_path / "raw" / snapshot.name)
    audit_path = tmp_path / "logs" / "robots_audit.json"
    audit_path.parent.mkdir(exist_ok=True)
    audit_path.write_bytes(ROBOTS.read_bytes())
    app = create_app(
        db_path=db_path,
        export_dir=export_dir,
        metrics_path=METRICS,
        robots_path=audit_path,

    )
    with TestClient(app) as client:
        yield client, calls, db_path, export_dir


def test_health_summary_and_device_search_pagination(api):
    client, _, _, _ = api

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()

    summary = client.get("/api/devices/summary").json()
    assert summary["device_count"] == 39
    assert summary["parameter_count"] == 312
    assert summary["completeness"] == pytest.approx(1.0)
    assert summary["robots"]["http_status"] == 403

    all_devices = client.get("/api/devices", params={"page": 1, "page_size": 10}).json()
    assert all_devices["total"] == 39
    assert len(all_devices["items"]) == 10
    assert all_devices["items"][0]["part_number"]

    sorted_rows = client.get("/api/devices?sort_by=vds_max&order=desc").json()["items"]
    volts = [row["vds_max"] for row in sorted_rows]
    assert volts == sorted(volts, reverse=True)
    assert client.get("/api/devices?sort_by=invalid").status_code == 400
    by_keyword = client.get("/api/devices", params={"keyword": "TK20A25D"}).json()
    assert by_keyword["total"] == 1
    assert by_keyword["items"][0]["package"] == "TO-220SIS"

    by_package = client.get("/api/devices", params={"package": "TO-247"}).json()
    assert by_package["total"] > 0
    assert all(row["package"] == "TO-247" for row in by_package["items"])

    by_voltage = client.get("/api/devices", params={"vds_min": 500, "vds_max": 650}).json()
    assert by_voltage["total"] > 0
    assert all(500 <= row["vds_max"] <= 650 for row in by_voltage["items"])


def test_device_detail_contains_source_parameters_and_history(api):
    client, _, _, _ = api
    response = client.get("/api/devices/TK20A25D")
    assert response.status_code == 200
    data = response.json()
    assert data["device"]["part_number"] == "TK20A25D"
    assert data["device"]["package"] == "TO-220SIS"
    assert len(data["parameters"]) == 8
    vth = {row["param_name"]: row for row in data["parameters"]}
    assert vth["vth_max"]["value"] == pytest.approx(3.5)
    assert vth["vth_max"]["raw_value"] == "3.5 V"
    assert vth["vth_max"]["test_condition"] == VTH_CONDITION
    assert vth["vth_max"]["source_url"].endswith("detail.TK20A25D.html")
    assert isinstance(data["history"], list)

    missing = client.get("/api/devices/UNKNOWN-MODEL")
    assert missing.status_code == 404


def test_crawler_logs_robots_and_idempotent_indexed_update(api):
    client, calls, db_path, export_dir = api
    logs = client.get("/api/crawler/logs")
    assert logs.status_code == 200
    data = logs.json()
    assert data["robots"]["http_status"] == 403
    assert len(data["items"]) == 39

    before = connect(db_path)
    try:
        counts_before = (
            before.execute("SELECT COUNT(*) FROM devices").fetchone()[0],
            before.execute("SELECT COUNT(*) FROM device_parameters").fetchone()[0],
        )
    finally:
        before.close()

    response = client.post("/api/crawler/run", json={"mode": "indexed"})
    assert response.status_code == 200
    assert response.json()["success"] == 39
    assert not calls
    assert (export_dir / "devices_cleaned.csv").exists()

    after = connect(db_path)
    try:
        counts_after = (
            after.execute("SELECT COUNT(*) FROM devices").fetchone()[0],
            after.execute("SELECT COUNT(*) FROM device_parameters").fetchone()[0],
        )
    finally:
        after.close()
    assert counts_after == counts_before == (39, 312)

    # Only the HTTP transport is mocked. Audit, logging and export run normally.
    live = client.post("/api/crawler/run", json={"mode": "live"})
    assert live.status_code == 200
    assert live.json()["failed"] == 1
    assert live.json()["blocked"] is True
    assert len(calls) == calls[0].call_count == 1
    assert calls[0].call_args.args[0] == ROBOTS_URL
    failure = client.get("/api/crawler/logs").json()["items"][0]
    assert failure["http_status"] == 403 and failure["status"] == "failed"
    assert client.post("/api/crawler/run", json={"mode":"invalid"}).status_code == 422


def test_metrics_nasa_records_and_real_curves(api):
    client, _, _, _ = api
    overview = client.get("/api/analysis/overview")
    assert overview.status_code == 200
    metrics = overview.json()
    for key in ("task1", "task2", "task3", "task4"):
        assert key in metrics

    records = client.get("/api/analysis/test-records")
    assert records.status_code == 200
    body = records.json()
    assert len(body["items"]) == 45
    assert body["summary"]["unverifiable"] == 45
    assert body["summary"]["reasons"]["model_not_in_database"] == 45
    sample = next(item for item in body["items"] if item["device_uid"] == "new_igbt_11")
    assert sample["check_status"] == "unverifiable"

    curves = client.get("/api/analysis/test-records/new_igbt_11/curves")
    assert curves.status_code == 200
    curve_data = curves.json()
    for name in ("turn_on", "leakage", "breakdown"):
        assert len(curve_data[name]) == 200
        assert len(curve_data[name][0]) == 2
    assert curve_data["features"]["device_uid"] == "new_igbt_11"

    for record in body["items"]:
        uid = record["device_uid"]
        item = client.get(f"/api/analysis/test-records/{uid}/curves").json()
        assert item["features"]["device_uid"] == item["device_uid"] == uid
        for name in ("turn_on", "leakage", "breakdown"):
            assert len(item[name]) == 200
            assert all(len(point) == 2 for point in item[name])

    missing = client.get("/api/analysis/test-records/not-a-device/curves")
    assert missing.status_code == 404


def test_parameter_check_normal_warning_breakdown_unverifiable_and_demo(api):
    client, _, _, _ = api
    base = {
        "part_number": "TK20A25D",
        "measured_params": {"device_type": "MOSFET", "vth_measured": 2.5},
        "test_conditions": {"vth_test_condition": VTH_CONDITION},
    }
    normal = client.post("/api/analysis/parameter-check", json=base)
    assert normal.status_code == 200
    assert normal.json()["status"] == "checked"

    warning = client.post(
        "/api/analysis/parameter-check",
        json={**base, "measured_params": {"device_type": "MOSFET", "vth_measured": 3.8}},
    )
    assert warning.status_code == 200
    assert warning.json()["status"] == "warning"
    assert warning.json()["checks"]["vth"]["deviation_v"] == pytest.approx(0.3)
    assert warning.json()["checks"]["vth"]["deviation_percent"] == pytest.approx(8.57142857)

    vbr_condition = "ID = 10 mA, VGS = 0 V, Ta = 25 °C"
    below = client.post(
        "/api/analysis/parameter-check",
        json={
            "part_number": "TK20A25D",
            "measured_params": {"device_type": "MOSFET", "V_BR": 240},
            "test_conditions": {"v_br_test_condition": vbr_condition},
        },
    ).json()
    at_boundary = client.post(
        "/api/analysis/parameter-check",
        json={
            "part_number": "TK20A25D",
            "measured_params": {"device_type": "MOSFET", "V_BR": 250},
            "test_conditions": {"v_br_test_condition": vbr_condition},
        },
    ).json()
    above = client.post(
        "/api/analysis/parameter-check",
        json={
            "part_number": "TK20A25D",
            "measured_params": {"device_type": "MOSFET", "V_BR": 275},
            "test_conditions": {"v_br_test_condition": vbr_condition},
        },
    ).json()
    assert below["status"] == "warning"
    assert below["checks"]["v_br_vs_vds_max"]["deviation_v"] == 10
    assert below["checks"]["v_br_vs_vds_max"]["passed"] is False
    assert at_boundary["checks"]["v_br_vs_vds_max"]["passed"] is True
    assert above["checks"]["v_br_vs_vds_max"]["passed"] is True

    unverifiable = client.post(
        "/api/analysis/parameter-check",
        json={"part_number": "IRF520Npbf", "measured_params": {"device_type": "MOSFET", "vth_measured": 3.4}, "test_conditions": {}},
    )
    assert unverifiable.status_code == 200
    assert unverifiable.json()["status"] == "unverifiable"
    assert unverifiable.json()["reason"] == "model_not_in_database"

    demo = client.post(
        "/api/analysis/parameter-check",
        json={**base, "measured_params": {"device_type": "MOSFET", "vth_measured": 3.8},
              "simulated_demo": True},
    )
    assert demo.status_code == 200
    assert demo.json()["status"] == "warning"
    assert demo.json()["reason"] == "simulated_demo"
    assert demo.json()["simulated_demo"] is True
    assert "simulated_demo" in demo.json()["message"]
    missing = client.post("/api/analysis/parameter-check",
                          json={**base, "test_conditions": {}, "simulated_demo": True})
    assert missing.json()["status"] == "unverifiable"


def test_csv_exports_and_root_page_are_served(api):
    client, _, _, _ = api
    for endpoint, expected_header in (
        ("/api/export/devices.csv", "part_number"),
        ("/api/export/parameters.csv", "param_name"),
        ("/api/export/nasa-check.csv", "device_uid"),
        ("/api/export/crawl-logs.csv", "url"),
    ):
        response = client.get(endpoint)
        assert response.status_code == 200, endpoint
        rows = list(csv.DictReader(response.content.decode("utf-8-sig").splitlines()))
        assert rows, endpoint
        assert expected_header in rows[0], endpoint

    page = client.get("/")
    assert page.status_code == 200
    assert "射频电源智能故障诊断平台" in page.text
    assert '<script type="module"' in page.text
    assets = BeautifulSoup(page.text, "html.parser").select("script[src]")
    assert assets
    for asset in assets:
        assert asset["src"].startswith("/")
        assert client.get(asset["src"]).status_code == 200


def test_crawler_default_and_concurrent_guard(api):
    client, calls, _, _ = api
    with client.app.state.crawl_lock:
        assert client.post("/api/crawler/run").status_code == 409
    task = client.post("/api/crawler/run").json()
    assert task["mode"] == "indexed" and task["imported"] == 39 and not calls
