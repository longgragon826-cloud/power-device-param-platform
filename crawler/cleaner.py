"""Normalize Toshiba device parameter strings into a stable numeric schema."""

from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation
from typing import Any

import pandas as pd


UNITS = {
    "vds_max": "V",
    "id_max": "A",
    "pd_max": "W",
    "vth_min": "V",
    "vth_max": "V",
    "rds_on_max": "Ω",
    "ciss_typ": "pF",
    "qg_typ": "nC",
}

_ALIASES = {
    "vds_max": {"vds", "vdss", "vdsmax", "vds_max", "drain_source_voltage"},
    "id_max": {"id", "idmax", "id_max", "drain_current", "continuous_drain_current"},
    "pd_max": {"pd", "pdmax", "pd_max", "power_dissipation", "total_power_dissipation"},
    "vth_min": {"vth_min", "vthmin", "gate_threshold_voltage_min", "gate_threshold_voltage_minimum"},
    "vth_max": {"vth_max", "vthmax", "gate_threshold_voltage_max", "gate_threshold_voltage_maximum"},
    "rds_on_max": {"rds_on", "rdson", "rds_on_max", "rdsonmax", "drain_source_on_resistance"},
    "ciss_typ": {"ciss", "ciss_typ", "input_capacitance", "input_capacitance_typ"},
    "qg_typ": {"qg", "qg_typ", "total_gate_charge", "gate_charge"},
}


def _key_token(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")


_ALIAS_TO_NAME = {
    _key_token(alias): name for name, aliases in _ALIASES.items() for alias in aliases
}
_ALIAS_TO_NAME.update({name: name for name in UNITS})

# Number and unit are deliberately parsed separately so the original source text
# remains available for audit. Datasheet conditions often follow in parentheses.
_NUMBER_AND_UNIT = re.compile(
    r"^\s*(?:≥|>=|≤|<=|>|<|~|≈)?\s*"
    r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*"
    r"(mΩ|MΩ|kΩ|Ω|ohms?|milli?ohms?|uΩ|µΩ|μΩ|nF|pF|uF|µF|μF|nC|pC|uC|µC|μC|mA|A|mW|W|kW|V|mV)?",
    re.IGNORECASE,
)


def _unit_factor(parameter: str, source_unit: str | None) -> Decimal | None:
    """Return a scale factor to the canonical unit, or None for bad units."""
    if not source_unit:
        return Decimal("1")  # Some source tables place the unit in the column heading.
    if source_unit == 'MΩ' and parameter == 'rds_on_max':
        return Decimal("1000000")
    unit = source_unit.lower().replace('μ', 'µ').replace('milliohm', 'mohm')
    unit = unit.replace("ohms", "Ω").replace("ohm", "Ω")
    unit = unit.replace("µ", "u")
    unit = unit.replace("ω", "Ω")
    if parameter in {"vds_max", "vth_min", "vth_max"}:
        return {"v": Decimal("1"), "mv": Decimal("0.001")}.get(unit)
    if parameter == "id_max":
        return {"a": Decimal("1"), "ma": Decimal("0.001")}.get(unit)
    if parameter == "pd_max":
        return {"w": Decimal("1"), "mw": Decimal("0.001"), "kw": Decimal("1000")}.get(unit)
    if parameter == "rds_on_max":
        normalized = unit.replace("ω", "Ω")
        return {"Ω": Decimal("1"), "mΩ": Decimal("0.001"), "kΩ": Decimal("1000"),
                "uΩ": Decimal("0.000001")}.get(normalized)
    if parameter == "ciss_typ":
        return {"pf": Decimal("1"), "nf": Decimal("1000"), "uf": Decimal("1000000")}.get(unit)
    if parameter == "qg_typ":
        return {"nc": Decimal("1"), "pc": Decimal("0.001"), "uc": Decimal("1000")}.get(unit)
    return None


def _parse_one(parameter: str, raw_value: Any) -> tuple[float | None, str | None]:
    if raw_value is None:
        return None, None
    text = str(raw_value).strip()
    if not text or text.upper() in {"N/A", "NA", "N.A.", "NONE", "NULL", "-", "—", "–"}:
        return None, None
    match = _NUMBER_AND_UNIT.fullmatch(text)
    if not match:
        return None, text
    try:
        number = Decimal(match.group(1))
    except InvalidOperation:
        return None, text
    if not number.is_finite():
        return None, text
    factor = _unit_factor(parameter, match.group(2))
    if factor is None:
        return None, text
    # P-channel maximum ratings are commonly printed with a minus sign. Store
    # their magnitude while retaining the signed source string. Threshold
    # voltages stay signed so their minimum/maximum ordering remains meaningful.
    if parameter in {"vds_max", "id_max"}:
        number = abs(number)
    value = number * factor
    try:
        result = float(value)
    except (OverflowError, ValueError):
        return None, text
    if not math.isfinite(result):
        return None, text
    return result, text


def clean_parameters(raw: dict[str, Any]) -> list[dict[str, Any]]:
    """Clean a mapping of parameter names to ``(value, test_condition)`` pairs.

    All eight canonical parameters are returned. Missing and unparseable source
    values have ``value=None`` and ``is_valid=0``. No value is imputed.
    """
    collected: dict[str, tuple[Any, Any]] = {}
    for supplied_name, supplied in raw.items():
        parameter = _ALIAS_TO_NAME.get(_key_token(str(supplied_name)))
        if parameter is None:
            continue
        if isinstance(supplied, (tuple, list)):
            value = supplied[0] if supplied else None
            condition = supplied[1] if len(supplied) > 1 else None
        elif isinstance(supplied, dict):
            value = supplied.get("raw_value", supplied.get("value"))
            condition = supplied.get("test_condition")
        else:
            value, condition = supplied, None
        # Prefer an explicit canonical key over an alias if both occur.
        if parameter not in collected or _key_token(str(supplied_name)) == parameter:
            collected[parameter] = (value, condition)

    rows: list[dict[str, Any]] = []
    for parameter, unit in UNITS.items():
        source, condition = collected.get(parameter, (None, None))
        value, raw_text = _parse_one(parameter, source)
        valid = value is not None and math.isfinite(value)
        if valid and parameter in {"vds_max", "id_max", "pd_max", "rds_on_max", "ciss_typ", "qg_typ"}:
            valid = value > 0
        rows.append({
            "param_name": parameter,
            "value": float(value) if valid else None,
            "unit": unit,
            "raw_value": raw_text,
            "test_condition": str(condition).strip() if condition not in (None, "", "-", "N/A") else None,
            "is_valid": int(valid),
        })

    # Cross-field consistency check for threshold limits.
    by_name = {row["param_name"]: row for row in rows}
    low, high = by_name["vth_min"], by_name["vth_max"]
    if low["is_valid"] and high["is_valid"] and low["value"] > high["value"]:
        low["is_valid"] = high["is_valid"] = 0
        low["value"] = high["value"] = None

    # Keep pandas in the normalization path so the returned rows are formed from
    # a consistent tabular schema regardless of sparse input mappings.
    frame = pd.DataFrame(rows, columns=[
        "param_name", "value", "unit", "raw_value", "test_condition", "is_valid"
    ])
    result = frame.to_dict(orient="records")
    for row in result:
        if pd.isna(row["value"]):
            row["value"] = None
        if pd.isna(row["raw_value"]):
            row["raw_value"] = None
        if pd.isna(row["test_condition"]):
            row["test_condition"] = None
        row["is_valid"] = int(row["is_valid"])
    return result


