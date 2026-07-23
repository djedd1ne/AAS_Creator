"""
routes.py — HTTP API of the aas-creator service.

Endpoints (this commit):
    GET  /api/health              liveness + effective config (no secrets)
    GET  /api/me                  identity + roles → UI decides which buttons to show
    POST /api/convert/preview     xlsx → conversion summary (dry run, no artifact)
    POST /api/convert/download    xlsx → AASX file stream (any authenticated user)

Commit 11 adds:
    POST /api/convert/upload      xlsx → publish to BaSyx registry (admin role)
"""
from __future__ import annotations
import io
import re

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from ..auth import AuthContext, get_auth
from ..config import settings
from ..core.converter import convert_xlsx

router = APIRouter(prefix="/api")

AASX_MEDIA = "application/asset-administration-shell-package"


# ── Shared helpers ──────────────────────────────────────────────────────────

def _safe_stem(filename: str) -> str:
    """'EGP 40-N-N-B.xlsx' → 'EGP_40-N-N-B' (header-safe download name)."""
    stem = (filename or "converted").rsplit(".", 1)[0]
    return re.sub(r"[^A-Za-z0-9_\-]", "_", stem) or "converted"


async def _read_xlsx(file: UploadFile) -> io.BytesIO:
    """Validate extension + size limit, return an in-memory buffer."""
    if not file.filename or not file.filename.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(400, "Please upload an .xlsx file")
    data = await file.read()
    limit = settings.max_upload_mb * 1024 * 1024
    if len(data) > limit:
        raise HTTPException(413, f"File exceeds {settings.max_upload_mb} MB limit")
    return io.BytesIO(data)


def _convert_or_422(buf: io.BytesIO):
    """Core's single hard error (not a template) → HTTP 422."""
    try:
        return convert_xlsx(buf)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


# ── Endpoints ───────────────────────────────────────────────────────────────

@router.get("/health")
async def health():
    """Liveness + config echo. Polled by the container HEALTHCHECK."""
    return {
        "status": "ok",
        "auth_enabled": settings.auth_enabled,
        "admin_role": settings.admin_role,
        "basyx_env_url": settings.basyx_env_url,
    }


@router.get("/me")
async def me(auth: AuthContext = Depends(get_auth)):
    """The AAS Creator UI component calls this once to decide whether to
    render only 'Download' or also 'Publish to server'."""
    return auth.to_dict()


@router.post("/convert/preview")
async def convert_preview(
    file: UploadFile = File(...),
    auth: AuthContext = Depends(get_auth),
):
    """Dry run: parse + build, return the summary only.
    The UI shows submodels, warnings, and DATA QUALITY flags before
    the user commits to download or publish."""
    buf = await _read_xlsx(file)
    result = _convert_or_422(buf)
    return result.summary


@router.post("/convert/download")
async def convert_download(
    file: UploadFile = File(...),
    auth: AuthContext = Depends(get_auth),
):
    """Any authenticated user: convert and stream the AASX back."""
    buf = await _read_xlsx(file)
    result = _convert_or_422(buf)
    stem = _safe_stem(file.filename)
    return StreamingResponse(
        io.BytesIO(result.aasx_bytes()),
        media_type=AASX_MEDIA,
        headers={
            "Content-Disposition": f'attachment; filename="{stem}.aasx"',
            "X-AAS-Id": result.aas_id,
            "X-Asset-Name": _safe_stem(result.meta.asset_name),
            "X-Warning-Count": str(len(result.warnings)),
        },
    )