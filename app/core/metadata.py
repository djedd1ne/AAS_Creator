"""
metadata.py — Extract asset-level metadata (manufacturer, product, serial)
from the parsed Nameplate submodel or a summary sheet.
"""
from __future__ import annotations
import uuid
from dataclasses import dataclass
from typing import List

import openpyxl

from .parser import ParsedSheet
from .values import strip_lang_tag, sanitize_id_short


@dataclass
class AssetMetadata:
    global_asset_id: str = ""
    asset_name: str = "Asset"
    manufacturer: str = ""
    product_designation: str = ""
    product_type: str = ""
    serial_number: str = ""
    order_code: str = ""
    article_number: str = ""
    data_quality_notes: list = None


_NAMEPLATE_FIELDS = {
    "urioftheproduct": "global_asset_id",
    "manufacturername": "manufacturer",
    "manufacturerproductdesignation": "product_designation",
    "manufacturerproducttype": "product_type",
    "serialnumber": "serial_number",
    "ordercodeofmanufacturer": "order_code",
    "productarticlenumberofmanufacturer": "article_number",
}


def extract_asset_metadata(parsed_sheets: List[ParsedSheet],
                           wb: openpyxl.Workbook) -> AssetMetadata:
    meta = AssetMetadata()

    # Optional summary sheet (Sheet1 / Summary / Overview / Asset)
    for name in wb.sheetnames:
        if name.lower() in ("sheet1", "summary", "overview", "asset"):
            for r in wb[name].iter_rows(values_only=True):
                key = str(r[0]).strip().lower() if r[0] else ""
                val = str(r[1]).strip() if len(r) > 1 and r[1] else ""
                if "selected product" in key or "product designation" in key:
                    meta.product_designation = val
                elif key == "manufacturer":
                    meta.manufacturer = val
                elif "article" in key:
                    meta.article_number = val

    # Nameplate submodel wins over summary
    for sheet in parsed_sheets:
        if "nameplate" not in sheet.sheet_name.lower():
            continue
        for elem in sheet.elements:
            attr = _NAMEPLATE_FIELDS.get(elem.id_short.lower())
            if not attr:
                continue
            val = str(elem.value or "").strip()
            val, _ = strip_lang_tag(val)
            if val:
                setattr(meta, attr, val)

    meta.data_quality_notes = []

    # Prefer ManufacturerProductType: in SCHUNK files it is the precise
    # type code and less prone to copy-paste errors than the designation.
    if meta.product_type:
        meta.asset_name = meta.product_type
    elif meta.product_designation:
        meta.asset_name = meta.product_designation
    elif meta.order_code:
        meta.asset_name = meta.order_code

    if (meta.product_type and meta.product_designation
            and meta.product_type != meta.product_designation):
        meta.data_quality_notes.append(
            f"Nameplate mismatch: ManufacturerProductDesignation="
            f"'{meta.product_designation}' vs ManufacturerProductType="
            f"'{meta.product_type}' — using ProductType for asset name")

    if not meta.global_asset_id:
        if meta.manufacturer and meta.article_number:
            meta.global_asset_id = (
                f"urn:{sanitize_id_short(meta.manufacturer)}:{meta.article_number}")
        else:
            meta.global_asset_id = f"urn:asset:{uuid.uuid4()}"
    return meta