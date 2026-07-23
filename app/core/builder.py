"""
builder.py — Build validated BaSyx AAS model objects from parsed sheets.

All BaSyx constraint pitfalls are handled BEFORE construction:
  AASd-002 (idShort charset)  → sanitize_id_short
  AASd-022 (unique idShort)   → per-namespace dedup with _NN suffixes
  AASd-108 (SML child type)   → mismatched children logged + skipped
  Type casting                → string fallback, never crashes
"""
from __future__ import annotations
import uuid
from typing import Dict, List, Optional, Set, Tuple

from basyx.aas import model

from .parser import ParsedElement, ParsedSheet
from .values import sanitize_id_short, is_empty_value

KNOWN_SUBMODEL_SEMANTICS = {
    "Nameplate":               "https://admin-shell.io/zvei/nameplate/2/0/Nameplate",
    "TechnicalData":           "https://admin-shell.io/ZVEI/TechnicalData/Submodel/1/2",
    "HandoverDocumentation":   "https://admin-shell.io/vdi/2770/1/0/Handover",
    "CarbonFootprint":         "https://admin-shell.io/idta/CarbonFootprint/CarbonFootprint/1/0/0",
    "MaintenanceInstructions": "https://admin-shell.io/idta/MaintenanceInstructions/1/0",
}


def make_semantic_ref(sid: Optional[str]) -> Optional[model.ExternalReference]:
    if not sid:
        return None
    return model.ExternalReference(
        (model.Key(type_=model.KeyTypes.GLOBAL_REFERENCE, value=sid),))


def make_description(text: Optional[str]) -> Optional[model.MultiLanguageTextType]:
    if not text or is_empty_value(text):
        return None
    return model.MultiLanguageTextType({"en": text[:1023]})


def _validated_id_short(elem: ParsedElement, used: Set[str],
                        warnings: List[str]) -> str:
    id_short = sanitize_id_short(elem.id_short)
    if id_short != elem.id_short.strip():
        warnings.append(
            f"Row {elem.row_num}: idShort '{elem.id_short}' → '{id_short}'")
    if id_short in used:
        n = max(elem.instance_index, 1)
        candidate = f"{id_short}_{n:02d}"
        while candidate in used:
            n += 1
            candidate = f"{id_short}_{n:02d}"
        warnings.append(
            f"Row {elem.row_num}: duplicate '{id_short}' renamed to '{candidate}'")
        id_short = candidate
    used.add(id_short)
    return id_short


def build_element(elem: ParsedElement, used: Set[str],
                  warnings: List[str]) -> Optional[model.SubmodelElement]:
    """Build one SubmodelElement; never raises."""
    id_short = _validated_id_short(elem, used, warnings)
    sem = make_semantic_ref(elem.semantic_id)
    desc = make_description(elem.description)
    t = elem.element_type

    try:
        if t.aas_type == "Property":
            try:
                return model.Property(
                    id_short=id_short,
                    value_type=t.xsd_type or model.datatypes.String,
                    value=elem.value, semantic_id=sem, description=desc)
            except (TypeError, ValueError):
                warnings.append(
                    f"Row {elem.row_num}: '{id_short}' stored as string (cast failed)")
                return model.Property(
                    id_short=id_short, value_type=model.datatypes.String,
                    value=str(elem.value) if elem.value else None,
                    semantic_id=sem, description=desc)

        if t.aas_type == "MLP":
            val = None
            if elem.value and not is_empty_value(str(elem.value)):
                val = model.MultiLanguageTextType({elem.lang: str(elem.value)})
            return model.MultiLanguageProperty(
                id_short=id_short, value=val, semantic_id=sem, description=desc)

        if t.aas_type == "File":
            v = str(elem.value) if elem.value and not is_empty_value(str(elem.value)) else None
            return model.File(
                id_short=id_short, content_type="application/octet-stream",
                value=v, semantic_id=sem, description=desc)

        if t.aas_type == "Range":
            return model.Range(
                id_short=id_short,
                value_type=t.xsd_type or model.datatypes.Double,
                semantic_id=sem, description=desc)

        if t.aas_type == "Ref":
            return model.Property(
                id_short=id_short, value_type=model.datatypes.String,
                value=str(elem.value) if elem.value else None,
                semantic_id=sem, description=desc)

        if t.aas_type == "SML":
            return model.SubmodelElementList(
                id_short=id_short,
                type_value_list_element=model.SubmodelElementCollection,
                semantic_id=sem, description=desc)

        if t.aas_type == "SMC":
            return model.SubmodelElementCollection(
                id_short=id_short, semantic_id=sem, description=desc)

    except Exception as exc:  # noqa: BLE001 — deliberate catch-all guard
        warnings.append(f"Row {elem.row_num}: '{id_short}' failed: {exc}")
    return None


def _add_to_container(parent, child, warnings: List[str], row_num: int) -> None:
    try:
        if isinstance(parent, model.SubmodelElementList):
            parent.value.append(child)
        elif isinstance(parent, model.SubmodelElementCollection):
            parent.value.add(child)
        else:
            warnings.append(f"Row {row_num}: '{parent.id_short}' not a container")
    except Exception as exc:  # AASd-108 / AASd-114 violations land here
        warnings.append(
            f"Row {row_num}: cannot add '{child.id_short}' "
            f"to '{parent.id_short}': {exc}")


def build_submodel(parsed: ParsedSheet, base_id: str
                   ) -> Tuple[Optional[model.Submodel], List[str]]:
    """Assemble one Submodel from a parsed sheet."""
    warnings: List[str] = []
    sm_id = f"{base_id}/submodels/{sanitize_id_short(parsed.submodel_id_short)}"

    sections = {e.section_path for e in parsed.elements}
    root_section = min(sections, key=len) if sections else ""

    roots: List[model.SubmodelElement] = []
    containers: Dict[str, model.SubmodelElement] = {}
    used_root: Set[str] = set()
    used_per: Dict[str, Set[str]] = {}

    for elem in parsed.elements:
        is_container = elem.element_type.aas_type in ("SMC", "SML")
        at_root = elem.section_path == root_section
        parent_key = sanitize_id_short(elem.parent_name) if elem.parent_name else None

        if at_root:
            used = used_root
        else:
            used = used_per.setdefault(parent_key or "__orphan__", set())

        aas_elem = build_element(elem, used, warnings)
        if aas_elem is None:
            continue

        if is_container:
            containers[sanitize_id_short(elem.id_short)] = aas_elem
            used_per.setdefault(aas_elem.id_short, set())

        if at_root:
            roots.append(aas_elem)
        elif parent_key and parent_key in containers:
            _add_to_container(containers[parent_key], aas_elem, warnings, elem.row_num)
        else:
            roots.append(aas_elem)

    try:
        sm = model.Submodel(
            id_=sm_id,
            id_short=sanitize_id_short(parsed.submodel_id_short),
            submodel_element=roots,
            semantic_id=make_semantic_ref(
                KNOWN_SUBMODEL_SEMANTICS.get(parsed.submodel_id_short)),
            kind=model.ModellingKind.INSTANCE,
        )
        return (sm, warnings)
    except Exception as exc:
        warnings.append(f"Submodel '{parsed.submodel_id_short}' failed: {exc}")
        return (None, warnings)


def build_shell(meta, aas_id: str, submodel_refs
                ) -> model.AssetAdministrationShell:
    """Build the AAS shell from extracted metadata."""
    asset_type = None
    if meta.manufacturer:
        asset_type = (f"urn:{sanitize_id_short(meta.manufacturer)}:"
                      f"{sanitize_id_short(meta.product_designation)}")

    desc = None
    if meta.product_designation:
        desc = model.MultiLanguageTextType(
            {"en": f"{meta.manufacturer} {meta.product_designation}".strip()})

    return model.AssetAdministrationShell(
        asset_information=model.AssetInformation(
            asset_kind=model.AssetKind.INSTANCE,
            global_asset_id=meta.global_asset_id,
            asset_type=asset_type,
        ),
        id_=aas_id,
        id_short=sanitize_id_short(meta.asset_name),
        description=desc,
        submodel=submodel_refs if submodel_refs else None,
    )