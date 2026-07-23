"""
auth.py — Keycloak JWT validation for the aas-creator service.

Validates the Bearer token the custom BaSyx Web UI (aas.djmekki.com)
already holds — same realm, no second login — extracts realm/client
roles, and exposes role-based dependencies for the API layer.

The validated raw token is carried on AuthContext.token so publish
endpoints can forward it to the BaSyx server (api.djmekki.com):
BaSyx-side RBAC then applies with the USER's identity, not a
service account. to_dict() deliberately omits the token so
/api/me never echoes credentials back to the browser.

Cloud Run notes:
- KEYCLOAK_URL must be the *public* HTTPS base URL of Keycloak
  (https://auth.djmekki.com) — the same host as the `iss` claim in
  the UI's tokens. Cloud Run cannot resolve docker-internal names.
- The JWKS cache is per-instance, in-memory. Instances are
  stateless; a cold start simply refetches once. No shared state,
  no Redis needed — the cache is a latency optimization only.
- Signature checks are offline between hourly JWKS refreshes:
  no per-request egress to Keycloak.
"""
from __future__ import annotations
import time
from typing import List, Optional

import httpx
from fastapi import Depends, HTTPException, Request
from jose import jwt, JWTError

from .config import settings


class AuthContext:
    def __init__(self, username: str, roles: List[str],
                 token: Optional[str] = None):
        self.username = username
        self.roles = roles
        self.token = token          # raw Bearer, for forwarding to BaSyx only

    @property
    def is_admin(self) -> bool:
        return settings.admin_role in self.roles

    def to_dict(self) -> dict:
        # NOTE: token intentionally excluded — this dict is the /api/me body
        return {"username": self.username, "roles": self.roles,
                "is_admin": self.is_admin}


# ── JWKS cache (per instance; rebuilt on Cloud Run cold start) ──────────────
_jwks_cache: dict = {"keys": None, "fetched_at": 0.0}
_JWKS_TTL = 3600  # seconds


async def _get_jwks() -> dict:
    now = time.time()
    if _jwks_cache["keys"] and now - _jwks_cache["fetched_at"] < _JWKS_TTL:
        return _jwks_cache["keys"]
    url = (f"{settings.keycloak_url.rstrip('/')}/realms/"
           f"{settings.keycloak_realm}/protocol/openid-connect/certs")
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        _jwks_cache["keys"] = resp.json()
        _jwks_cache["fetched_at"] = now
        return _jwks_cache["keys"]


def _extract_roles(claims: dict) -> List[str]:
    """Union of realm roles and every client's roles — finds the 'admin'
    role whether it was assigned realm-level (realm_access) or on the
    basyx-web-ui client (resource_access)."""
    roles: List[str] = []
    roles += claims.get("realm_access", {}).get("roles", [])
    for client_data in claims.get("resource_access", {}).values():
        roles += client_data.get("roles", [])
    return sorted(set(roles))


async def get_auth(request: Request) -> AuthContext:
    """FastAPI dependency: validate Bearer token, return AuthContext."""
    if not settings.auth_enabled:
        # Dev mode: no real token exists, so nothing to forward downstream.
        return AuthContext(username="dev-user",
                           roles=[settings.admin_role],
                           token=None)

    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(401, "Missing Bearer token")
    token = auth_header[7:]

    try:
        jwks = await _get_jwks()
        claims = jwt.decode(
            token, jwks,
            algorithms=["RS256"],
            audience=settings.keycloak_audience or None,
            options={"verify_aud": bool(settings.keycloak_audience)},
        )
    except JWTError as exc:
        raise HTTPException(401, f"Invalid token: {exc}") from exc
    except httpx.HTTPError as exc:
        # Keycloak JWKS endpoint unreachable — OUR dependency failed, not
        # the caller's token: 503 (retryable), never 401.
        raise HTTPException(503, f"Keycloak unreachable: {exc}") from exc

    username = claims.get("preferred_username", claims.get("sub", "unknown"))
    return AuthContext(username=username,
                       roles=_extract_roles(claims),
                       token=token)


async def require_admin(auth: AuthContext = Depends(get_auth)) -> AuthContext:
    """Dependency for endpoints that publish to the BaSyx server."""
    if not auth.is_admin:
        raise HTTPException(
            403, f"Role '{settings.admin_role}' required to publish to the server")
    return auth