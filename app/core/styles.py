"""
styles.py — Map SCHUNK/IDTA template "Data Style / Field Type" strings
to AAS element types and XSD value types.
"""
from __future__ import annotations
import re
from dataclasses import dataclass
from typing import Optional

from basyx.aas import model


@dataclass
class ElementTypeInfo:
    """Result of classifying a Data Style cell."""
    aas_type: str                    # Property | MLP | SMC | SML | File | Range | Ref
    xsd_type: Optional[type] = None  # basyx datatypes class (for Property/Range)


_XSD_MAP = {
    "string":   model.datatypes.String,
    "double":   model.datatypes.Double,
    "float":    model.datatypes.Float,
    "decimal":  model.datatypes.Decimal,
    "int":      model.datatypes.Int,
    "integer":  model.datatypes.Int,
    "long":     model.datatypes.Long,
    "boolean":  model.datatypes.Boolean,
    "datetime": model.datatypes.DateTime,
    "date":     model.datatypes.Date,
}

# Rows that are template instructions, not data (SCHUNK templates)
TEMPLATE_PLACEHOLDERS = {
    "arbitraryproperty", "arbitrarymlp", "arbitraryfile",
    "arbitrarysmc", "arbitrarysml", "arbitraryrange",
    "arbitraryblob", "arbitraryreferenceelement", "section",
}


def is_template_placeholder(id_short: str) -> bool:
    return id_short.strip().lower() in TEMPLATE_PLACEHOLDERS


def parse_data_style(raw: str) -> ElementTypeInfo:
    """
    Classify a Data Style string from the SCHUNK IDTA template.

    Handles all variants observed in production files:
      "String (Text)", "Property (double)", "Property [boolean]",
      "MultiLanguage Property", "SMC", "SubmodelElementCollection",
      "SML", "SubmodelElementList", "File", "Range", "Date",
      "AnyUri", "Boolean", "ReferenceElement", ...
    """
    s = (raw or "").strip().lower()

    if s in ("smc", "submodelelementcollection"):
        return ElementTypeInfo("SMC")
    if s in ("sml", "submodelelementlist"):
        return ElementTypeInfo("SML")
    if "multilanguage" in s:
        return ElementTypeInfo("MLP")
    if s == "file":
        return ElementTypeInfo("File")
    if s == "range":
        return ElementTypeInfo("Range", model.datatypes.Double)
    if s.startswith("referenceelement"):
        return ElementTypeInfo("Ref")
    if s.startswith("submodelelement"):
        return ElementTypeInfo("SMC")

    m = re.match(r"property\s*[\(\[](\w+)[\)\]]", s)
    if m:
        return ElementTypeInfo("Property", _XSD_MAP.get(m.group(1).lower(),
                                                        model.datatypes.String))
    if s in ("string", "string (text)", "source", "anyuri"):
        return ElementTypeInfo("Property", model.datatypes.String)
    if s == "boolean":
        return ElementTypeInfo("Property", model.datatypes.Boolean)
    if s == "date":
        return ElementTypeInfo("Property", model.datatypes.Date)

    return ElementTypeInfo("Property", model.datatypes.String)