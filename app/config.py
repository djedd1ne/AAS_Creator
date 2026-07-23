"""
config.py — Environment-driven configuration for the aas-creator service.

Every variable documented in .env.example is read here, once, at import.
Nothing else in the codebase touches os.getenv directly.
"""
from __future__ import annotations
import os
from dataclasses import dataclass, field
from typing import List


def _bool(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes")


@dataclass
class Settings:
    # ── Auth ────────────────────────────────────────────────
    auth_enabled: bool = field(
        default_factory=lambda: _bool("AUTH_ENABLED", "false"))
    keycloak_url: str = field(
        default_factory=lambda: os.getenv("KEYCLOAK_URL", "http://keycloak:8080"))
    keycloak_realm: str = field(
        default_factory=lambda: os.getenv("KEYCLOAK_REALM", "BaSyx"))
    keycloak_audience: str = field(
        default_factory=lambda: os.getenv("KEYCLOAK_AUDIENCE", ""))
    admin_role: str = field(
        default_factory=lambda: os.getenv("ADMIN_ROLE", "admin"))

    # ── BaSyx targets ───────────────────────────────────────
    basyx_env_url: str = field(
        default_factory=lambda: os.getenv("BASYX_ENV_URL",
                                          "http://aas-environment:8081"))

    # ── Service ─────────────────────────────────────────────
    cors_origins: List[str] = field(
        default_factory=lambda: [
            o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",")])
    max_upload_mb: int = field(
        default_factory=lambda: int(os.getenv("MAX_UPLOAD_MB", "20")))


settings = Settings()