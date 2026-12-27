"""Authentication cryptography, JWT/cookie handling, CSRF verification, and RBAC dependencies."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, Request, Response
from pymongo.asynchronous.database import AsyncDatabase

from backend.app.core.config import Settings, get_settings
from backend.app.core.db import get_database
from backend.app.core.errors import QuoteAIError
from backend.app.models.schemas import Role

_ph = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=1)
_rate_buckets: dict[str, list[float]] = defaultdict(list)


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except (VerifyMismatchError, ValueError, TypeError):
        return False


def generate_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def check_rate_limit(bucket_key: str, *, limit: int = 20, window_seconds: int = 60) -> None:
    now = time.monotonic()
    cutoff = now - window_seconds
    recent = [ts for ts in _rate_buckets[bucket_key] if ts > cutoff]
    if len(recent) >= limit:
        raise QuoteAIError(429, "RATE_LIMITED", "Too many requests. Please wait and retry.")
    recent.append(now)
    _rate_buckets[bucket_key] = recent


def create_access_token(
    *,
    user_id: str,
    email: str,
    org_id: str | None,
    session_id: str,
    roles: list[str],
    role_version: int,
    is_sample: bool = False,
    settings: Settings | None = None,
) -> str:
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    payload = {
        "iss": "quoteai",
        "sub": user_id,
        "email": email,
        "org_id": org_id,
        "sid": session_id,
        "roles": roles,
        "rv": role_version,
        "sample": is_sample,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=cfg.jwt_access_ttl_seconds)).timestamp()),
        "jti": secrets.token_hex(12),
    }
    return jwt.encode(payload, cfg.jwt_secret, algorithm="HS256")


def decode_access_token(token: str, settings: Settings | None = None) -> dict[str, Any]:
    cfg = settings or get_settings()
    try:
        return dict(
            jwt.decode(
                token,
                cfg.jwt_secret,
                algorithms=["HS256"],
                issuer="quoteai",
            )
        )
    except jwt.ExpiredSignatureError as exc:
        raise QuoteAIError(401, "SESSION_EXPIRED", "Session expired. Please sign in again.") from exc
    except jwt.InvalidTokenError as exc:
        raise QuoteAIError(401, "INVALID_TOKEN", "Authentication token is invalid.") from exc


def sign_csrf(session_id: str, settings: Settings | None = None) -> str:
    cfg = settings or get_settings()
    nonce = secrets.token_hex(16)
    mac = hmac.new(
        cfg.csrf_secret.encode("utf-8"),
        f"{session_id}:{nonce}".encode(),
        hashlib.sha256,
    ).hexdigest()
    return f"{nonce}.{mac}"


def verify_csrf_token(cookie_val: str | None, header_val: str | None) -> bool:
    if not cookie_val or not header_val:
        return False
    return secrets.compare_digest(cookie_val, header_val)


def set_auth_cookies(
    response: Response,
    *,
    access_token: str,
    refresh_token: str,
    csrf_token: str,
    settings: Settings | None = None,
) -> None:
    cfg = settings or get_settings()
    response.set_cookie(
        key="quoteai_access",
        value=access_token,
        httponly=True,
        secure=cfg.cookie_secure,
        samesite="lax",
        max_age=cfg.jwt_access_ttl_seconds,
        path="/",
    )
    response.set_cookie(
        key="quoteai_refresh",
        value=refresh_token,
        httponly=True,
        secure=cfg.cookie_secure,
        samesite="lax",
        max_age=cfg.jwt_refresh_ttl_seconds,
        path="/",
    )
    response.set_cookie(
        key="quoteai_csrf",
        value=csrf_token,
        httponly=False,
        secure=cfg.cookie_secure,
        samesite="lax",
        max_age=cfg.jwt_refresh_ttl_seconds,
        path="/",
    )


def clear_auth_cookies(response: Response) -> None:
    for name in ("quoteai_access", "quoteai_refresh", "quoteai_csrf"):
        response.delete_cookie(name, path="/")


class AuthContext:
    """Verified caller identity, active tenant, and DB-checked roles."""

    def __init__(
        self,
        *,
        user_id: str,
        email: str,
        full_name: str,
        org_id: str | None,
        session_id: str,
        roles: list[Role],
        can_download_exports: bool,
        is_sample: bool,
    ) -> None:
        self.user_id = user_id
        self.email = email
        self.full_name = full_name
        self.org_id = org_id
        self.session_id = session_id
        self.roles = roles
        self.can_download_exports = can_download_exports
        self.is_sample = is_sample

    def has_any_role(self, *allowed: Role) -> bool:
        return any(r in self.roles for r in allowed)

    def can_view_costs(self) -> bool:
        return self.has_any_role(Role.OWNER, Role.CATALOG_MANAGER, Role.APPROVER)


def _extract_token_from_request(request: Request) -> tuple[str | None, bool]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:].strip(), False
    cookie_tok = request.cookies.get("quoteai_access")
    if cookie_tok:
        return cookie_tok, True
    return None, False


def get_db_dependency(
    settings: Annotated[Settings, Depends(get_settings)],
) -> AsyncDatabase[dict[str, Any]]:
    """FastAPI dependency resolving MongoDB database from injected Settings."""
    if not settings.database_configured:
        raise QuoteAIError(503, "DB_UNAVAILABLE", "Workspace services are not connected yet.")
    return get_database(settings)


async def get_auth_context(
    request: Request,
    db: Annotated[AsyncDatabase[dict[str, Any]], Depends(get_db_dependency)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthContext:
    token, via_cookie = _extract_token_from_request(request)
    if not token:
        raise QuoteAIError(401, "UNAUTHENTICATED", "Authentication required.")

    if via_cookie and request.method in ("POST", "PUT", "PATCH", "DELETE"):
        csrf_cookie = request.cookies.get("quoteai_csrf")
        csrf_header = request.headers.get("X-CSRF-Token")
        if csrf_cookie and not verify_csrf_token(csrf_cookie, csrf_header):
            raise QuoteAIError(403, "CSRF_FAILED", "Missing or invalid CSRF token.")

    claims = decode_access_token(token, settings)
    user_id = str(claims["sub"])
    session_id = str(claims.get("sid", ""))
    is_sample = bool(claims.get("sample", False))

    if is_sample:
        org_id = claims.get("org_id")
        return AuthContext(
            user_id=user_id,
            email=str(claims.get("email", "sample@quoteai.demo")),
            full_name="Sample Visitor",
            org_id=str(org_id) if org_id else None,
            session_id=session_id,
            roles=[Role.OWNER],
            can_download_exports=True,
            is_sample=True,
        )

    session_doc = await db.sessions.find_one({"_id": session_id, "user_id": user_id})
    if not session_doc or session_doc.get("revoked_at") is not None:
        raise QuoteAIError(401, "SESSION_REVOKED", "Session has been revoked.")

    user_doc = await db.users.find_one({"_id": user_id})
    if not user_doc:
        raise QuoteAIError(401, "USER_NOT_FOUND", "User account no longer exists.")

    pwd_changed_at = user_doc.get("password_changed_at")
    if pwd_changed_at is not None and int(claims.get("iat", 0)) < int(pwd_changed_at.timestamp()):
        raise QuoteAIError(401, "SESSION_INVALIDATED", "Password was reset; please sign in again.")

    header_org = request.headers.get("X-Workspace-Id")
    org_id = header_org or session_doc.get("org_id") or claims.get("org_id")

    roles: list[Role] = []
    can_download = False
    if org_id:
        mem = await db.memberships.find_one(
            {"org_id": str(org_id), "user_id": user_id, "status": "active"}
        )
        if not mem:
            raise QuoteAIError(403, "MEMBERSHIP_REVOKED", "Workspace membership is not active.")
        if not header_org and int(mem.get("role_version", 1)) != int(claims.get("rv", 1)):
            raise QuoteAIError(401, "ROLE_CHANGED", "Workspace permissions changed; refresh session.")
        roles = [Role(r) for r in mem.get("roles", [])]
        can_download = bool(mem.get("can_download_exports", True))

    return AuthContext(
        user_id=user_id,
        email=str(user_doc["email"]),
        full_name=str(user_doc.get("full_name", "")),
        org_id=str(org_id) if org_id else None,
        session_id=session_id,
        roles=roles,
        can_download_exports=can_download,
        is_sample=False,
    )


def require_workspace(
    ctx: Annotated[AuthContext, Depends(get_auth_context)],
) -> AuthContext:
    if not ctx.org_id:
        raise QuoteAIError(400, "WORKSPACE_REQUIRED", "Complete workspace onboarding first.")
    return ctx


def require_roles(*allowed: Role):
    async def _dep(ctx: Annotated[AuthContext, Depends(require_workspace)]) -> AuthContext:
        if not ctx.has_any_role(*allowed):
            raise QuoteAIError(
                403,
                "FORBIDDEN",
                "You do not have permission to perform this action.",
                {"required_roles": [r.value for r in allowed]},
            )
        return ctx

    return _dep
