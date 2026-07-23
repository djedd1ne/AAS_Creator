"""
values.py — Parse and cast "Actual Value" cells from SCHUNK templates.

Handles: @lang suffixes, Excel serial dates, openpyxl datetimes,
placeholder text ("n/a", "tbd"), and safe casting to BaSyx datatypes.
"""
from __future__ import annotations
import datetime
import decimal
import re
from typing import Any, Optional, Tuple

from basyx.aas import model


def strip_lang_tag(raw: str) -> Tuple[str, str]:
    """'SCHUNK GmbH@en' → ('SCHUNK GmbH', 'en'); no tag → (raw, 'en')."""
    if not raw:
        return ("", "en")
    m = re.match(r"^(.+?)@([a-z]{2}(?:-[a-zA-Z]+)?)$", raw.strip())
    if m:
        return (m.group(1).strip(), m.group(2))
    return (raw.strip(), "en")


def is_empty_value(val: Any) -> bool:
    """True for None, '', 'n/a', 'tbd', 'to be confirmed', etc."""
    if val is None:
        return True
    v = str(val).strip().lower()
    return v in ("", "none", "n/a", "tbd", "to be confirmed", "not applicable")


def cast_value(raw_val: Any, xsd_type: type) -> Tuple[Any, Optional[str]]:
    """
    Cast a raw cell value to the BaSyx datatype.
    Returns (value, warning) — warning is None on clean cast.
    Never raises.
    """
    if raw_val is None:
        return (None, None)

    if isinstance(raw_val, datetime.datetime):
        if xsd_type == model.datatypes.Date:
            return (model.datatypes.Date(raw_val.year, raw_val.month, raw_val.day), None)
        return (raw_val, None)

    s = str(raw_val).strip()
    if is_empty_value(s):
        return (None, None)
    s, _ = strip_lang_tag(s)
    if not s:
        return (None, None)

    try:
        if xsd_type == model.datatypes.Boolean:
            return (s.lower() in ("true", "1", "yes"), None)
        if xsd_type in (model.datatypes.Double, model.datatypes.Float):
            return (float(s), None)
        if xsd_type == model.datatypes.Decimal:
            return (decimal.Decimal(s), None)
        if xsd_type in (model.datatypes.Int, model.datatypes.Long):
            return (int(float(s)), None)
        if xsd_type == model.datatypes.Date:
            if s.replace(".", "").isdigit() and float(s) > 30000:
                base = datetime.datetime(1899, 12, 30)
                dt = base + datetime.timedelta(days=int(float(s)))
                return (model.datatypes.Date(dt.year, dt.month, dt.day), None)
            parts = s.split("-")
            if len(parts) == 3:
                return (model.datatypes.Date(int(parts[0]), int(parts[1]), int(parts[2])), None)
            return (s, None)
        return (s, None)
    except (ValueError, TypeError, ArithmeticError) as exc:
        return (s, f"cast warning: {exc}")


def sanitize_id_short(raw: str) -> str:
    """Make idShort AAS-compliant: [a-zA-Z_][a-zA-Z0-9_]*, max 128 chars."""
    s = re.sub(r"[^a-zA-Z0-9_]", "_", str(raw).strip())
    if s and s[0].isdigit():
        s = "_" + s
    return s[:128] or "Unknown"