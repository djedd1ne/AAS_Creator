"""
main.py — FastAPI application factory for the aas-creator service.

Run locally:
    make run          # uvicorn app.main:app --reload --port 8085
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.routes import router
from .config import settings

app = FastAPI(
    title="AAS Creator",
    description=(
        "Converts SCHUNK IDTA-template XLSX files into AAS packages. "
        "Role-based: any authenticated user can download the AASX; "
        f"the '{settings.admin_role}' role can publish to the BaSyx registry."
    ),
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(router)