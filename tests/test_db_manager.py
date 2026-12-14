import csv
import sqlite3

import pytest

from database.db_manager import connect, export_csv, log_crawl, upsert_device, upsert_test_record


@pytest.fixture
def db(tmp_path):
    connection = connect(tmp_path / "devices.db")
    yield connection
    connection.close()


def sample_device():
    return {
        "manufacturer": "Toshiba",
        "part_number": "TK20A25D",
        "device_type": "MOSFET",
        "package": "TO-220",
        "datasheet_url": "https://example.invalid/datasheet.pdf",
        "datasheet_version": "1.0",
        "source_url": "https://example.invalid/device.html",
    }


def sample_parameters(value=2.1):
    return [
        {
            "param_name": "vth_min",
            "value": value,
            "unit": "V",
            "raw_value": "2.1 V",
            "test_condition": "Id=1mA",
            "is_valid": True,
        }
    ]


def test_device_and_parameters_upsert_without_duplicates(db):
    first_id = upsert_device(db, sample_device(), sample_parameters())
    second_id = upsert_device(db, sample_device(), sample_parameters())
    assert first_id == second_id
    assert db.execute("SELECT COUNT(*) FROM devices").fetchone()[0] == 1
    assert db.execute("SELECT COUNT(*) FROM device_parameters").fetchone()[0] == 1
    assert db.execute("SELECT COUNT(*) FROM parameter_history").fetchone()[0] == 0


def test_parameter_changes_are_recorded(db):
    device_id = upsert_device(db, sample_device(), sample_parameters(2.1))
    upsert_device(db, sample_device(), sample_parameters(2.5))
    history = db.execute(
        "SELECT device_id, param_name, old_value, new_value, unit FROM parameter_history"
    ).fetchone()
    assert tuple(history) == (device_id, "vth_min", 2.1, 2.5, "V")
    assert db.execute("SELECT value FROM device_parameters").fetchone()[0] == 2.5


def test_float_cleanup_does_not_create_false_history_but_real_change_does(db):
    device = sample_device()
    upsert_device(db, device, sample_parameters(0.018000000000000002))

    # An offline replay corrects a previous binary float artifact.
    upsert_device(db, device, sample_parameters(0.018))
    assert db.execute("SELECT COUNT(*) FROM parameter_history").fetchone()[0] == 0
    assert db.execute("SELECT value FROM device_parameters").fetchone()[0] == 0.018

    # A change larger than floating-point representation noise is retained.
    upsert_device(db, device, sample_parameters(0.0181))
    history = db.execute(
        "SELECT old_value, new_value FROM parameter_history"
    ).fetchone()
    assert tuple(history) == (0.018, 0.0181)


def test_crawl_log_and_test_record_upsert(db):
    log_id = log_crawl(
        db,
        batch_id="batch-a",
        url="https://example.invalid/device.html",
        part_number="TK20A25D",
        http_status=200,
        status="success",
        elapsed_ms=12.5,
    )
    assert db.execute("SELECT status FROM crawl_logs WHERE id = ?", (log_id,)).fetchone()[0] == "success"

    device_id = upsert_device(db, sample_device(), sample_parameters())
    record = {
        "device_uid": "sample-001",
        "device_type": "MOSFET",
        "device_model": "TK20A25D",
        "part_id": "1",
        "cohort": "new",
        "is_aged": False,
        "features_json": {"V_BR": 650.0},
        "test_conditions": {"vth_current_a": 0.00025},
        "v_br_measured": 650.0,
        "matched_device_id": device_id,
        "check_status": "unverifiable",
        "deviation_summary": {"reason": "demo"},
        "checked_at": "2026-01-01T00:00:00+00:00",
    }
    first_id = upsert_test_record(db, record)
    second_id = upsert_test_record(db, {**record, "v_br_measured": 651.0})
    assert first_id == second_id
    assert db.execute("SELECT COUNT(*) FROM test_records").fetchone()[0] == 1
    row = db.execute("SELECT * FROM test_records").fetchone()
    assert row["v_br_measured"] == 651.0
    assert row["matched_device_id"] == device_id


def test_export_csv_has_wide_and_long_device_data(db, tmp_path):
    upsert_device(db, sample_device(), sample_parameters())
    log_crawl(db, url="https://example.invalid/device.html", status="success")
    outputs = export_csv(db, tmp_path / "processed")
    assert set(outputs) == {"devices_cleaned", "device_parameters", "crawl_logs"}
    with outputs["devices_cleaned"].open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 1
    assert rows[0]["part_number"] == "TK20A25D"
    assert rows[0]["vth_min"] == "2.1"
    assert "vds_max" in rows[0]
    with outputs["device_parameters"].open(encoding="utf-8-sig", newline="") as stream:
        long_rows = list(csv.DictReader(stream))
    assert len(long_rows) == 1
    assert long_rows[0]["raw_value"] == "2.1 V"
    with outputs["crawl_logs"].open(encoding="utf-8-sig", newline="") as stream:
        crawl_rows = list(csv.DictReader(stream))
    assert len(crawl_rows) == 1


def test_foreign_key_and_required_values(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO device_parameters (device_id, param_name, updated_at) VALUES (999, 'vds_max', 'now')")
    with pytest.raises(ValueError):
        upsert_device(db, {"manufacturer": "Toshiba", "part_number": " "}, [])
