from crawler.cleaner import UNITS, clean_parameters


def _rows(raw):
    return {row["param_name"]: row for row in clean_parameters(raw)}


def test_converts_core_units_and_keeps_raw_values_and_conditions():
    rows = _rows({
        "vds_max": ("250 V", "ID=1 mA"),
        "id_max": ("20 A", "TC=25°C"),
        "pd_max": ("100 W", "TC=25°C"),
        "vth_min": ("2.0 V", "ID=1 mA"),
        "vth_max": ("4.0 V", "ID=1 mA"),
        "rds_on_max": ("100 mΩ", "VGS=10 V, ID=10 A"),
        "ciss_typ": ("2.55 nF", "VDS=25 V, VGS=0 V, f=1 MHz"),
        "qg_typ": ("35 nC", "VDD=50 V, VGS=10 V, ID=20 A"),
    })

    assert {name: row["value"] for name, row in rows.items()} == {
        "vds_max": 250.0,
        "id_max": 20.0,
        "pd_max": 100.0,
        "vth_min": 2.0,
        "vth_max": 4.0,
        "rds_on_max": 0.1,
        "ciss_typ": 2550.0,
        "qg_typ": 35.0,
    }
    assert rows["rds_on_max"]["raw_value"] == "100 mΩ"
    assert rows["rds_on_max"]["test_condition"] == "VGS=10 V, ID=10 A"
    assert all(row["is_valid"] == 1 for row in rows.values())
    assert {name: row["unit"] for name, row in rows.items()} == UNITS


def test_missing_values_are_null_and_never_imputed():
    rows = _rows({"vds_max": ("N/A", None), "id_max": ("-", None), "pd_max": ("", None)})
    for row in rows.values():
        assert row["value"] is None
        assert row["is_valid"] == 0


def test_p_channel_negative_ratings_are_magnitudes_and_raw_text_is_preserved():
    rows = _rows({
        "vds_max": ("-60 V", "VGS=0 V"),
        "id_max": ("-10 A", "TC=25°C"),
        "vth_min": ("-4.0 V", "ID=-1 mA"),
        "vth_max": ("-2.0 V", "ID=-1 mA"),
    })
    assert rows["vds_max"]["value"] == 60
    assert rows["id_max"]["value"] == 10
    assert rows["vds_max"]["raw_value"] == "-60 V"
    # Threshold limits stay signed, so vth_min <= vth_max remains valid.
    assert rows["vth_min"]["value"] == -4
    assert rows["vth_max"]["value"] == -2
    assert rows["vth_min"]["is_valid"] == rows["vth_max"]["is_valid"] == 1


def test_inconsistent_thresholds_and_nonpositive_ratings_fail_validation():
    rows = _rows({
        "vth_min": ("5 V", "ID=1 mA"),
        "vth_max": ("3 V", "ID=1 mA"),
        "rds_on_max": ("0 mΩ", "VGS=10 V"),
        "qg_typ": ("bad value", "VGS=10 V"),
    })
    for name in ("vth_min", "vth_max", "rds_on_max", "qg_typ"):
        assert rows[name]["value"] is None
        assert rows[name]["is_valid"] == 0
    assert rows["qg_typ"]["raw_value"] == "bad value"


def test_unit_conversion_has_stable_float_representation():
    rows = _rows({"rds_on_max": "18 mΩ"})
    assert rows["rds_on_max"]["value"] == 0.018
    assert repr(rows["rds_on_max"]["value"]) == "0.018"

    # Exercise a second normalized value seen in the Toshiba catalog.
    rows = _rows({"rds_on_max": "820 mΩ"})
    assert rows["rds_on_max"]["value"] == 0.82
    assert repr(rows["rds_on_max"]["value"]) == "0.82"

