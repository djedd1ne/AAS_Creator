"""
parser.py — Parse SCHUNK IDTA-template Excel sheets into structured data.

Sheet anatomy (as used by SCHUNK):
    [numbered section header]  e.g. "1.1 Properties of the SMC 'ContactInformation'"
    [column header row]        "Element Name (idShort) | Obligation | ..."
    [data rows ...]
    (pattern repeats; repeated section numbers = repeated template instances)

Columns: A=idShort  B=Obligation  C=DataStyle  D=Description
         E=SemanticID  F=ExampleValue  G=ActualValue
"""
from __future__ import annotations
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .styles import ElementTypeInfo, parse_data_style, is_template_placeholder
from .values import strip_lang_tag, is_empty_value, cast_value


@dataclass
class ParsedElement:
    row_num: int
    id_short: str
    element_type: ElementTypeInfo
    value: object
    semantic_id: Optional[str]
    description: Optional[str]
    obligation: Optional[str]
    section_path: str
    parent_name: Optional[str]
    lang: str = "en"
    instance_index: int = 0


@dataclass
class ParsedSheet:
    sheet_name: str
    submodel_id_short: str
    elements: List[ParsedElement] = field(default_factory=list)


_SECTION_RE = re.compile(r"^(\d+\.[\d.]*)\s+(.+)")
_HEADER_CELL = "Element Name (idShort)"


def _extract_container_name(header_text: str) -> Optional[str]:
    """Pull the SMC/SML name from a section header."""
    m = re.search(r"'([^']+)'", header_text)
    if m:
        return m.group(1)
    m = re.search(
        r"(?:SMC|SML|SubmodelElementCollection|SubmodelElementList):\s*(\S+)",
        header_text)
    if m:
        return m.group(1)
    return None


def parse_sheet(ws, sheet_name: str, keep_empty: bool = False
                ) -> Tuple[Optional[ParsedSheet], List[str]]:
    """
    Parse one worksheet. Returns (ParsedSheet | None, warnings).
    Returns None if the sheet doesn't match the SCHUNK template pattern.
    """
    rows = list(ws.iter_rows(values_only=True))
    if len(rows) < 5:
        return (None, [])

    result = ParsedSheet(sheet_name=sheet_name, submodel_id_short="")
    warnings: List[str] = []

    current_section = ""
    current_parent: Optional[str] = None
    section_seen: Dict[str, int] = {}
    instance_idx = 0

    for row_idx, row in enumerate(rows, 1):
        col_a = str(row[0]).strip() if row[0] else ""

        sec = _SECTION_RE.match(col_a)
        if sec:
            sec_num = sec.group(1).rstrip(".")
            header_text = sec.group(2).strip()
            if not result.submodel_id_short:
                name = _extract_container_name(header_text)
                result.submodel_id_short = name or header_text.split()[-1].strip("'\"")
            else:
                current_parent = _extract_container_name(header_text)
            current_section = sec_num
            section_seen[sec_num] = section_seen.get(sec_num, 0) + 1
            instance_idx = section_seen[sec_num] - 1
            continue

        if col_a == _HEADER_CELL or not col_a or col_a == "None":
            continue
        if is_template_placeholder(col_a):
            continue

        obligation = str(row[1]).strip() if len(row) > 1 and row[1] else None
        data_style = str(row[2]).strip() if len(row) > 2 and row[2] else ""
        description = str(row[3]).strip() if len(row) > 3 and row[3] else None
        semantic_id = str(row[4]).strip() if len(row) > 4 and row[4] else None
        actual_val = row[6] if len(row) > 6 else None

        if semantic_id in ("None", ""):
            semantic_id = None
        if description in ("None", ""):
            description = None

        etype = parse_data_style(data_style)
        is_container = etype.aas_type in ("SMC", "SML")

        if not is_container and not keep_empty and is_empty_value(actual_val):
            continue

        lang = "en"
        parsed_val = None
        if etype.aas_type == "MLP":
            vs = str(actual_val).strip() if actual_val is not None else ""
            vs, lang = strip_lang_tag(vs)
            parsed_val = vs if not is_empty_value(vs) else None
        elif etype.aas_type == "Property" and etype.xsd_type:
            parsed_val, warn = cast_value(actual_val, etype.xsd_type)
            if warn:
                warnings.append(f"Row {row_idx} ({col_a}): {warn}")
        elif not is_container:
            vs = str(actual_val).strip() if actual_val is not None else ""
            parsed_val = vs if not is_empty_value(vs) else None

        result.elements.append(ParsedElement(
            row_num=row_idx, id_short=col_a, element_type=etype,
            value=parsed_val, semantic_id=semantic_id, description=description,
            obligation=obligation, section_path=current_section,
            parent_name=current_parent, lang=lang, instance_index=instance_idx,
        ))

    if not result.submodel_id_short:
        return (None, warnings)
    return (result, warnings)