"""
test_conversion.py — Contract tests for the conversion core.

Run:  make test   (or: .venv/bin/pytest tests/ -v)

Fixture convention (see commit 0): tests/fixtures/ is git-ignored
because SCHUNK xlsx files are company product data. Copy any
SCHUNK IDTA-template file in as sample.xlsx, or point AAS_TEST_XLSX
at one. Without a fixture the suite skips instead of failing.
"""
from __future__ import annotations
import io
import os

import pytest

SAMPLE = os.getenv("AAS_TEST_XLSX", "tests/fixtures/sample.xlsx")

pytestmark = pytest.mark.skipif(
    not os.path.isfile(SAMPLE), reason=f"fixture {SAMPLE} not found")


# ── The one-shell / five-submodels contract ────────────────────────────────

def test_convert_produces_one_shell_and_submodels():
    from app.core.converter import convert_xlsx
    from basyx.aas import model

    result = convert_xlsx(SAMPLE)
    shells = [o for o in result.object_store
              if isinstance(o, model.AssetAdministrationShell)]
    sms = [o for o in result.object_store if isinstance(o, model.Submodel)]

    assert len(shells) == 1
    assert len(sms) >= 1
    assert not result.errors
    # AASd-131: shell must carry a global asset id
    assert shells[0].asset_information.global_asset_id


def test_shell_references_resolve():
    from app.core.converter import convert_xlsx
    from basyx.aas import model

    result = convert_xlsx(SAMPLE)
    shell = [o for o in result.object_store
             if isinstance(o, model.AssetAdministrationShell)][0]
    for ref in shell.submodel:
        assert ref.resolve(result.object_store) is not None


# ── Byte-stream exporters (the FastAPI path) ───────────────────────────────

def test_buffer_input_equals_path_input():
    from app.core.converter import convert_xlsx

    with open(SAMPLE, "rb") as f:
        from_buf = convert_xlsx(io.BytesIO(f.read()))
    from_path = convert_xlsx(SAMPLE)
    assert ([s["name"] for s in from_buf.summary["submodels"]]
            == [s["name"] for s in from_path.summary["submodels"]])


def test_aasx_bytes_round_trip():
    from app.core.converter import convert_xlsx
    from basyx.aas import model
    from basyx.aas.adapter.aasx import AASXReader, DictSupplementaryFileContainer

    data = convert_xlsx(SAMPLE).aasx_bytes()
    assert len(data) > 1000

    store = model.DictIdentifiableStore()
    fstore = DictSupplementaryFileContainer()
    with AASXReader(io.BytesIO(data)) as reader:
        reader.read_into(store, fstore)
    assert any(isinstance(o, model.AssetAdministrationShell) for o in store)


def test_json_bytes_reload_through_sdk():
    from app.core.converter import convert_xlsx
    from basyx.aas import model
    from basyx.aas.adapter import json as aas_json

    payload = convert_xlsx(SAMPLE).json_bytes().decode("utf-8")
    store = model.DictIdentifiableStore()
    aas_json.read_aas_json_file_into(store, io.StringIO(payload))
    assert any(isinstance(o, model.AssetAdministrationShell) for o in store)


# ── Constraint cleanliness (AASd-022, recursive) ───────────────────────────

def _assert_unique(elements, path=""):
    from basyx.aas import model
    seen = set()
    for e in elements:
        assert e.id_short not in seen, f"duplicate at {path}/{e.id_short}"
        seen.add(e.id_short)
        if isinstance(e, model.SubmodelElementCollection):
            _assert_unique(e.value, f"{path}/{e.id_short}")


def test_no_duplicate_id_shorts_in_any_namespace():
    from app.core.converter import convert_xlsx
    from basyx.aas import model

    result = convert_xlsx(SAMPLE)
    for obj in result.object_store:
        if isinstance(obj, model.Submodel):
            _assert_unique(obj.submodel_element, obj.id_short)


# ── The summary contract (future /preview response body) ───────────────────

def test_summary_shape():
    from app.core.converter import convert_xlsx

    s = convert_xlsx(SAMPLE).summary
    for key in ("asset_name", "manufacturer", "global_asset_id", "aas_id",
                "submodels", "skipped_sheets", "warning_count",
                "warnings", "errors"):
        assert key in s, key
    assert s["warning_count"] == len(s["warnings"])
    for sm in s["submodels"]:
        assert set(sm) == {"name", "elements", "sheet"}


# ── Error contract: exactly one hard failure mode ──────────────────────────

def test_non_template_workbook_raises_value_error():
    import openpyxl
    from app.core.converter import convert_xlsx

    wb = openpyxl.Workbook()
    wb.active.title = "NotATemplate"
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    with pytest.raises(ValueError):
        convert_xlsx(buf)


def test_id_overrides_are_respected():
    from app.core.converter import convert_xlsx

    result = convert_xlsx(
        SAMPLE,
        asset_id_override="https://example.com/asset/override",
        aas_id_override="urn:aas:test:override",
    )
    assert result.meta.global_asset_id == "https://example.com/asset/override"
    assert result.aas_id == "urn:aas:test:override"