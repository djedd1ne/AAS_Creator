"""
converter.py — Public API of the conversion core.

    from app.core.converter import convert_xlsx
    result = convert_xlsx("EGP_40.xlsx")
    result.write_aasx("out.aasx")
    result.write_json("out.json")
"""
from __future__ import annotations
import datetime
import io
import uuid
from dataclasses import dataclass, field
from typing import List, Optional

import openpyxl

from basyx.aas import model
from basyx.aas.adapter import aasx
from basyx.aas.adapter.json import write_aas_json_file
from pyecma376_2 import OPCCoreProperties

from .parser import parse_sheet, ParsedSheet
from .metadata import extract_asset_metadata, AssetMetadata
from .builder import build_submodel, build_shell
from .values import sanitize_id_short


@dataclass
class ConversionResult:
    object_store: model.DictIdentifiableStore
    file_store: aasx.DictSupplementaryFileContainer
    meta: AssetMetadata
    aas_id: str
    submodels: List[dict] = field(default_factory=list)
    skipped_sheets: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    @property
    def summary(self) -> dict:
        return {
            "asset_name": self.meta.asset_name,
            "manufacturer": self.meta.manufacturer,
            "global_asset_id": self.meta.global_asset_id,
            "aas_id": self.aas_id,
            "submodels": self.submodels,
            "skipped_sheets": self.skipped_sheets,
            "warning_count": len(self.warnings),
            "warnings": self.warnings,
            "errors": self.errors,
        }

    def write_json(self, path_or_buf) -> None:
        write_aas_json_file(path_or_buf, self.object_store)

    def write_aasx(self, path_or_buf) -> None:
        with aasx.AASXWriter(path_or_buf) as writer:
            writer.write_all_aas_objects(
                "/aasx/aas_data.xml",
                objects=self.object_store,
                file_store=self.file_store,
            )
            cp = OPCCoreProperties()
            cp.creator = "aas-creator service"
            cp.created = datetime.datetime.now()
            writer.write_core_properties(cp)

    def aasx_bytes(self) -> bytes:
        buf = io.BytesIO()
        self.write_aasx(buf)
        return buf.getvalue()

    def json_bytes(self) -> bytes:
        buf = io.StringIO()
        self.write_json(buf)
        return buf.getvalue().encode("utf-8")


def convert_xlsx(
    xlsx_path_or_buf,
    asset_id_override: Optional[str] = None,
    aas_id_override: Optional[str] = None,
    keep_empty: bool = False,
) -> ConversionResult:
    """
    Convert a SCHUNK IDTA-template XLSX into AAS objects.
    Raises ValueError only if no template sheets are found at all.
    """
    wb = openpyxl.load_workbook(xlsx_path_or_buf, data_only=True)

    parsed_sheets: List[ParsedSheet] = []
    skipped: List[str] = []
    warnings: List[str] = []

    for name in wb.sheetnames:
        parsed, sheet_warnings = parse_sheet(wb[name], name, keep_empty=keep_empty)
        warnings.extend(sheet_warnings)
        if parsed:
            parsed_sheets.append(parsed)
        else:
            skipped.append(name)

    if not parsed_sheets:
        raise ValueError("No IDTA template sheets found in this workbook.")

    meta = extract_asset_metadata(parsed_sheets, wb)
    if meta.data_quality_notes:
        warnings.extend(f"DATA QUALITY: {n}" for n in meta.data_quality_notes)
    if asset_id_override:
        meta.global_asset_id = asset_id_override

    aas_id = aas_id_override or (
        f"urn:aas:{sanitize_id_short(meta.asset_name)}:{uuid.uuid4().hex[:8]}")

    store = model.DictIdentifiableStore()
    fstore = aasx.DictSupplementaryFileContainer()
    refs = set()

    result = ConversionResult(
        object_store=store, file_store=fstore, meta=meta, aas_id=aas_id,
        skipped_sheets=skipped, warnings=warnings,
    )

    for parsed in parsed_sheets:
        sm, sm_warnings = build_submodel(parsed, aas_id)
        result.warnings.extend(sm_warnings)
        if sm:
            store.add(sm)
            refs.add(model.ModelReference.from_referable(sm))
            result.submodels.append({
                "name": parsed.submodel_id_short,
                "elements": len(list(sm.submodel_element)),
                "sheet": parsed.sheet_name,
            })
        else:
            result.errors.append(f"Sheet '{parsed.sheet_name}' failed to build")

    store.add(build_shell(meta, aas_id, refs))
    return result