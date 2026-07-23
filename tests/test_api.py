"""
test_api.py — Endpoint tests (dev mode: AUTH_ENABLED=false).

The auth layer itself has its own RS256 verification (commit 9);
here we test the HTTP surface: status codes, headers, body shapes,
and the size/extension/422 gates.
"""
from __future__ import annotations
import io
import os

import pytest

SAMPLE = os.getenv("AAS_TEST_XLSX", "tests/fixtures/sample.xlsx")
needs_fixture = pytest.mark.skipif(
    not os.path.isfile(SAMPLE), reason=f"fixture {SAMPLE} not found")


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app)


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert "admin_role" in body


def test_me_dev_mode_is_admin(client):
    r = client.get("/api/me")
    assert r.status_code == 200
    body = r.json()
    assert body["is_admin"] is True
    assert body["username"] == "dev-user"


@needs_fixture
def test_preview_returns_summary(client):
    with open(SAMPLE, "rb") as f:
        r = client.post("/api/convert/preview",
                        files={"file": ("sample.xlsx", f)})
    assert r.status_code == 200
    body = r.json()
    assert body["submodels"] and body["global_asset_id"]
    assert body["warning_count"] == len(body["warnings"])


@needs_fixture
def test_download_streams_valid_aasx(client):
    with open(SAMPLE, "rb") as f:
        r = client.post("/api/convert/download",
                        files={"file": ("My File (v2).xlsx", f)})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith(
        "application/asset-administration-shell-package")
    # sanitized filename, no spaces/parens
    assert 'filename="My_File__v2_.aasx"' in r.headers["content-disposition"]
    assert r.headers["x-aas-id"].startswith("urn:aas:")

    # the streamed bytes are a real AASX package
    from basyx.aas import model
    from basyx.aas.adapter.aasx import AASXReader, DictSupplementaryFileContainer
    store = model.DictIdentifiableStore()
    fstore = DictSupplementaryFileContainer()
    with AASXReader(io.BytesIO(r.content)) as reader:
        reader.read_into(store, fstore)
    assert any(isinstance(o, model.AssetAdministrationShell) for o in store)


def test_rejects_wrong_extension(client):
    r = client.post("/api/convert/preview",
                    files={"file": ("evil.exe", b"MZ...")})
    assert r.status_code == 400


def test_rejects_oversized_upload(client):
    from app.config import settings
    original = settings.max_upload_mb
    settings.max_upload_mb = 0          # everything is now too big
    try:
        r = client.post("/api/convert/preview",
                        files={"file": ("big.xlsx", b"x" * 1024)})
        assert r.status_code == 413
    finally:
        settings.max_upload_mb = original


def test_non_template_xlsx_maps_to_422(client):
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.title = "NotATemplate"
    buf = io.BytesIO()
    wb.save(buf)
    r = client.post("/api/convert/preview",
                    files={"file": ("wrong.xlsx", buf.getvalue())})
    assert r.status_code == 422