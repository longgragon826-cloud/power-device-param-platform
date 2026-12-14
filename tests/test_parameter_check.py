from __future__ import annotations

import csv

from analysis.parameter_check import evaluate_measurement, import_nasa_records
from database.db_manager import connect, upsert_device

TK20A25D_VTH_CONDITION = "VDS = 10 V, ID = 1 mA, Ta = 25 \u00b0C"


def _add_toshiba(db):
    return upsert_device(
        db,
        {
            "manufacturer": "Toshiba",
            "part_number": "TK20A25D",
            "device_type": "MOSFET",
            "package": "TO-220SIS",
            "source_url": "https://toshiba.semicon-storage.com/example",
        },
        [
            {"param_name": "vth_min", "value": 1.5, "unit": "V", "raw_value": "1.5 V", "test_condition": TK20A25D_VTH_CONDITION, "is_valid": True},
            {"param_name": "vth_max", "value": 3.5, "unit": "V", "raw_value": "3.5 V", "test_condition": TK20A25D_VTH_CONDITION, "is_valid": True},
            {"param_name": "vds_max", "value": 250, "unit": "V", "raw_value": "250 V", "test_condition": "-", "is_valid": True},
        ],
    )


def test_exact_match_and_strict_condition_comparability():
    db = connect(":memory:")
    _add_toshiba(db)
    ordinary = evaluate_measurement(
        db,
        "TK20A25D",
        {"device_type": "MOSFET", "vth_measured": 3.8},
        {"unrelated": TK20A25D_VTH_CONDITION[:-8]},
    )
    assert ordinary["status"] == "unverifiable"
    assert ordinary["reason"] == "test_condition_not_comparable"
    assert ordinary["checks"] == {}

    demo = evaluate_measurement(
        db,
        "TK20A25D",
        {"device_type": "MOSFET", "vth_measured": 3.8},
        {"vth_test_condition": TK20A25D_VTH_CONDITION},
        simulated_demo=True,
    )
    assert demo["status"] == "warning"
    assert demo["checks"]["vth"]["passed"] is False
    assert demo["checks"]["vth"]["reference_max_v"] == 3.5
    assert "simulated_demo" in demo["message"]
    db.close()


def test_model_and_device_type_mismatch_are_unverifiable():
    db = connect(":memory:")
    _add_toshiba(db)
    absent = evaluate_measurement(db, "TK20A25", {"device_type": "MOSFET"}, {})
    assert absent["status"] == "unverifiable"
    assert absent["reason"] == "model_not_in_database"

    mismatch = evaluate_measurement(db, "TK20A25D", {"device_type": "IGBT"}, {})
    assert mismatch["status"] == "unverifiable"
    assert mismatch["reason"] == "device_type_or_model_mismatch"
    db.close()


def test_ambiguous_manufacturer_invalid_bounds_and_nonfinite_measurement():
    db = connect(":memory:")
    _add_toshiba(db)
    upsert_device(
        db,
        {"manufacturer": "Another manufacturer", "part_number": "TK20A25D", "device_type": "MOSFET"},
        [],
    )
    ambiguous = evaluate_measurement(db, "TK20A25D", {"device_type": "MOSFET", "vth_measured": 3.8}, {})
    assert ambiguous["status"] == "unverifiable"
    assert ambiguous["reason"] == "ambiguous_official_model"
    db.close()

    db = connect(":memory:")
    device_id = _add_toshiba(db)
    db.execute("UPDATE device_parameters SET is_valid = 0 WHERE device_id = ? AND param_name = 'vth_max'", (device_id,))
    invalid_reference = evaluate_measurement(
        db,
        "TK20A25D",
        {"device_type": "MOSFET", "vth_measured": 3.8},
        {"vth_test_condition": TK20A25D_VTH_CONDITION},
        simulated_demo=True,
    )
    assert invalid_reference["status"] == "unverifiable"
    assert invalid_reference["checks"] == {}
    nonfinite = evaluate_measurement(
        db,
        "TK20A25D",
        {"device_type": "MOSFET", "vth_measured": float("nan")},
        {"vth_test_condition": TK20A25D_VTH_CONDITION},
        simulated_demo=True,
    )
    assert nonfinite["status"] == "unverifiable"
    assert nonfinite["checks"] == {}
    db.close()


def test_nasa_import_upserts_and_exports(tmp_path):
    db = connect(":memory:")
    _add_toshiba(db)
    features = tmp_path / "features.csv"
    fields = [
        "device_uid", "device_type", "device_model", "part_id", "cohort", "is_aged",
        "V_GE_th", "V_BR", "I_D_max", "I_leak_vmax", "R_off_vmax", "V_GE_th_slope",
    ]
    with features.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerow({
            "device_uid": "sample_1", "device_type": "MOSFET", "device_model": "IRF520Npbf",
            "part_id": "1", "cohort": "new_mosfet", "is_aged": "0", "V_GE_th": "3.35",
            "V_BR": "114.2", "I_D_max": "0.0003", "I_leak_vmax": "0.00002",
            "R_off_vmax": "5280292", "V_GE_th_slope": "0.0017",
        })
    config = tmp_path / "config.yaml"
    config.write_text("task2:\n  vth_current_a: 0.00025\n  vth_valid_range: [3.0, 6.5]\n", encoding="utf-8")
    export = tmp_path / "nasa_parameter_check.csv"
    first = import_nasa_records(db, features, config, export)
    second = import_nasa_records(db, features, config, export)
    assert first["records"] == second["records"] == 1
    assert first["unverifiable"] == 1
    assert first["reasons"] == {"model_not_in_database": 1}
    assert db.execute("SELECT COUNT(*) FROM test_records").fetchone()[0] == 1
    record = db.execute("SELECT * FROM test_records").fetchone()
    assert record["v_br_measured"] == 114.2
    assert record["check_status"] == "unverifiable"
    assert export.exists()
    db.close()

def test_breakdown_is_a_one_sided_check_only_with_known_conditions():
    db = connect(":memory:")
    _add_toshiba(db)

    def check(volts, condition):
        return evaluate_measurement(db, "TK20A25D", {"device_type": "MOSFET", "V_BR": volts},
                                    {"v_br_test_condition": condition})

    assert check(240, "-")["status"] == "unverifiable"
    condition = "ID = 10 mA, VGS = 0 V, Ta = 25 °C"
    db.execute("UPDATE device_parameters SET test_condition=? WHERE param_name='vds_max'", (condition,))
    assert check(240, "ID = 10 mA")["status"] == "unverifiable"
    assert check(240, condition)["checks"]["v_br_vs_vds_max"]["deviation_percent"] == 4
    assert check(240, condition)["status"] == "warning"
    assert check(250, condition)["status"] == "checked"
    assert check(275, condition)["status"] == "checked"
    db.close()
