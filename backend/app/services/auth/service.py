"""First-party authentication, workspace onboarding, invitations, RBAC, and sample isolation."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from pymongo import DESCENDING, ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from backend.app.core.audit import record_audit_event
from backend.app.core.config import Settings, get_settings
from backend.app.core.errors import QuoteAIError
from backend.app.core.security import (
    AuthContext,
    check_rate_limit,
    create_access_token,
    generate_token,
    hash_password,
    hash_token,
    sign_csrf,
    verify_password,
)
from backend.app.core.storage import PrivateStorage, detect_and_validate_upload
from backend.app.models.schemas import (
    ApprovalPolicy,
    MemberInviteRequest,
    MemberUpdateRequest,
    Role,
    WorkspaceCreate,
    WorkspaceUpdate,
)

_VERIFY_TTL_HOURS = 24
_RESET_TTL_HOURS = 1
_INVITE_TTL_DAYS = 7
_RESEND_COOLDOWN_SECONDS = 60

_DEFAULT_TAX_COMPONENTS = [
    {"name": "CGST", "rate_pct": "9.00"},
    {"name": "SGST", "rate_pct": "9.00"},
]

_DEFAULT_TERMS = [
    "Payment Terms: Net 30 days from invoice date.",
    "Delivery Terms: Ex-Works warehouse unless specified otherwise.",
    "Validity: Quotation valid for the stated validity period only.",
]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _as_aware_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    base = base[:40] or "workspace"
    return f"{base}-{uuid.uuid4().hex[:6]}"


def _serialize_workspace(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    if not doc:
        return None
    policy = doc.get("approval_policy") or ApprovalPolicy().model_dump()
    tax_components = doc.get("tax_config") or doc.get("tax_components") or _DEFAULT_TAX_COMPONENTS
    return {
        "_id": str(doc["_id"]),
        "name": doc["name"],
        "slug": doc["slug"],
        "quote_prefix": doc.get("quote_prefix", "QAI"),
        "default_currency": doc.get("default_currency", "INR"),
        "timezone": doc.get("timezone", "Asia/Kolkata"),
        "validity_days": int(doc.get("validity_days", 30)),
        "address": doc.get("address", ""),
        "gstin": doc.get("gstin", ""),
        "contact_email": doc.get("contact_email", ""),
        "contact_phone": doc.get("contact_phone", ""),
        "bank_details": doc.get("bank_details", ""),
        "fulfilment_locations": list(doc.get("fulfilment_locations") or ["Main Warehouse"]),
        "standard_terms": list(doc.get("standard_terms") or _DEFAULT_TERMS),
        "logo_blob_key": doc.get("logo_blob_key"),
        "approval_policy": policy,
        "tax_components": tax_components,
        "retention_days": int(doc.get("retention_days", 365)),
        "is_sample": bool(doc.get("is_sample", False)),
    }


async def dispatch_email(
    db: AsyncDatabase[dict[str, Any]],
    *,
    to_email: str,
    subject: str,
    body: str,
    token: str | None,
    purpose: str,
    settings: Settings | None = None,
) -> str:
    """Send transactional email via Resend when configured; write to dev_outbox in non-prod."""
    cfg = settings or get_settings()
    now = _utcnow()
    delivery_status = "setup_required"

    if not cfg.is_production:
        await db.dev_outbox.insert_one(
            {
                "_id": f"out_{uuid.uuid4().hex[:14]}",
                "to_email": _normalize_email(to_email),
                "subject": subject,
                "body": body,
                "token": token,
                "purpose": purpose,
                "created_at": now,
            }
        )
        delivery_status = "dev_outbox"

    if cfg.resend_api_key:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    "https://api.resend.com/emails",
                    headers={
                        "Authorization": f"Bearer {cfg.resend_api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "from": cfg.email_from,
                        "to": [_normalize_email(to_email)],
                        "subject": subject,
                        "text": body,
                    },
                )
                if cfg.is_production and not resp.is_success:
                    delivery_status = "delivery_failed"
                if resp.status_code in (200, 201, 202):
                    delivery_status = "sent"
        except httpx.HTTPError:
            if cfg.is_production:
                delivery_status = "delivery_failed"

    return delivery_status


async def list_dev_outbox(
    db: AsyncDatabase[dict[str, Any]],
    *,
    to_email: str | None = None,
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """Return non-production email outbox messages; forbidden/404 in production."""
    cfg = settings or get_settings()
    if cfg.is_production:
        raise QuoteAIError(404, "NOT_FOUND", "Endpoint is unavailable in production.")
    query: dict[str, Any] = {}
    if to_email:
        query["to_email"] = _normalize_email(to_email)
    cursor = db.dev_outbox.find(query).sort("created_at", DESCENDING).limit(50)
    return [doc async for doc in cursor]


async def _issue_session_tokens(
    db: AsyncDatabase[dict[str, Any]],
    *,
    user_doc: dict[str, Any],
    org_id: str | None,
    roles: list[Role],
    role_version: int,
    family_id: str | None = None,
    user_agent: str = "",
    is_sample: bool = False,
    settings: Settings | None = None,
) -> dict[str, Any]:
    cfg = settings or get_settings()
    now = _utcnow()
    session_id = f"ses_{uuid.uuid4().hex[:18]}"
    fam_id = family_id or f"fam_{uuid.uuid4().hex[:16]}"
    refresh_token = generate_token(32)
    refresh_hash = hash_token(refresh_token)
    csrf_token = sign_csrf(session_id, cfg)

    if not is_sample:
        await db.sessions.insert_one(
            {
                "_id": session_id,
                "user_id": str(user_doc["_id"]),
                "org_id": org_id,
                "refresh_hash": refresh_hash,
                "family_id": fam_id,
                "revoked_at": None,
                "expires_at": now + timedelta(seconds=cfg.jwt_refresh_ttl_seconds),
                "user_agent": user_agent[:240],
                "created_at": now,
            }
        )

    access_token = create_access_token(
        user_id=str(user_doc["_id"]),
        email=str(user_doc["email"]),
        org_id=org_id,
        session_id=session_id,
        roles=[r.value for r in roles],
        role_version=role_version,
        is_sample=is_sample,
        settings=cfg,
    )
    return {
        "session_id": session_id,
        "access_token": access_token,
        "refresh_token": refresh_token,
        "csrf_token": csrf_token,
    }


async def register_user(
    db: AsyncDatabase[dict[str, Any]],
    *,
    email: str,
    password: str,
    full_name: str,
    client_ip: str = "local",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Create a user account and dispatch a single-use email verification token."""
    cfg = settings or get_settings()
    norm_email = _normalize_email(email)
    if cfg.is_production and (not cfg.resend_api_key or "@example.com" in cfg.email_from):
        raise QuoteAIError(503, "EMAIL_UNAVAILABLE", "Account verification is currently unavailable. Please try again later.")
    check_rate_limit(f"register:{client_ip}:{norm_email}", limit=10, window_seconds=60)

    if not password.strip() or len(password) < 8:
        raise QuoteAIError(
            400, "WEAK_PASSWORD", "Password must be at least 8 non-empty characters."
        )

    now = _utcnow()
    user_id = f"usr_{uuid.uuid4().hex[:14]}"
    user_doc = {
        "_id": user_id,
        "email": norm_email,
        "full_name": full_name.strip(),
        "password_hash": hash_password(password),
        "email_verified": False,
        "verified_at": None,
        "password_changed_at": None,
        "created_at": now,
    }
    try:
        await db.users.insert_one(user_doc)
    except DuplicateKeyError as exc:
        raise QuoteAIError(
            409, "EMAIL_EXISTS", "An account with this email already exists."
        ) from exc

    raw_token = generate_token(32)
    await db.email_tokens.insert_one(
        {
            "_id": f"etk_{uuid.uuid4().hex[:14]}",
            "user_id": user_id,
            "token_hash": hash_token(raw_token),
            "purpose": "verify_email",
            "expires_at": now + timedelta(hours=_VERIFY_TTL_HOURS),
            "used_at": None,
            "created_at": now,
        }
    )

    verify_url = f"{cfg.app_base_url.rstrip('/')}/verify-email?token={raw_token}"
    body_text = (
        f"Hello {full_name.strip()},\n\n"
        f"Verify your QuoteAI account by opening:\n{verify_url}\n\n"
        f"This link expires in {_VERIFY_TTL_HOURS} hours."
    )
    delivery_status = await dispatch_email(
        db,
        to_email=norm_email,
        subject="Verify your QuoteAI email address",
        body=body_text,
        token=raw_token,
        purpose="verify_email",
        settings=cfg,
    )

    out: dict[str, Any] = {
        "user": {
            "id": user_id,
            "email": norm_email,
            "full_name": user_doc["full_name"],
            "email_verified": False,
        },
        "verification_required": True,
        "email_delivery_status": delivery_status,
        "setup_required": delivery_status in {"setup_required", "delivery_failed"},
    }
    if not cfg.is_production:
        out["dev_outbox"] = {
            "to_email": norm_email,
            "subject": "Verify your QuoteAI email address",
            "body": body_text,
            "token": raw_token,
            "purpose": "verify_email",
            "created_at": now.isoformat(),
        }
    return out


async def verify_email_token(
    db: AsyncDatabase[dict[str, Any]],
    *,
    token: str,
) -> dict[str, Any]:
    """Verify email via single-use hashed token with expiry check."""
    now = _utcnow()
    tok_hash = hash_token(token.strip())
    tok_doc = await db.email_tokens.find_one({"token_hash": tok_hash, "purpose": "verify_email"})
    if not tok_doc:
        raise QuoteAIError(400, "INVALID_TOKEN", "Verification token is invalid.")
    if tok_doc.get("used_at") is not None:
        raise QuoteAIError(400, "TOKEN_ALREADY_USED", "Verification token has already been used.")
    if _as_aware_utc(tok_doc["expires_at"]) < now:
        raise QuoteAIError(400, "TOKEN_EXPIRED", "Verification token has expired.")

    claimed = await db.email_tokens.find_one_and_update(
        {"_id": tok_doc["_id"], "used_at": None},
        {"$set": {"used_at": now}},
        return_document=ReturnDocument.AFTER,
    )
    if not claimed:
        raise QuoteAIError(400, "TOKEN_ALREADY_USED", "Verification token has already been used.")

    await db.users.update_one(
        {"_id": tok_doc["user_id"]},
        {"$set": {"email_verified": True, "verified_at": now}},
    )
    return {"verified": True}


async def resend_verification_email(
    db: AsyncDatabase[dict[str, Any]],
    *,
    email: str,
    client_ip: str = "local",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Resend verification link enforcing a strict 60-second cooldown."""
    cfg = settings or get_settings()
    norm_email = _normalize_email(email)
    check_rate_limit(f"resend_verify:{client_ip}:{norm_email}", limit=10, window_seconds=300)

    user_doc = await db.users.find_one({"email": norm_email})
    if not user_doc:
        return {"sent": True, "email_delivery_status": "queued"}
    if user_doc.get("email_verified"):
        return {"sent": True, "already_verified": True}

    now = _utcnow()
    latest = await db.email_tokens.find_one(
        {"user_id": user_doc["_id"], "purpose": "verify_email"},
        sort=[("created_at", DESCENDING)],
    )
    if latest and latest.get("created_at"):
        elapsed = (now - _as_aware_utc(latest["created_at"])).total_seconds()
        if elapsed < _RESEND_COOLDOWN_SECONDS:
            retry_after = int(_RESEND_COOLDOWN_SECONDS - elapsed) + 1
            raise QuoteAIError(
                429,
                "RESEND_COOLDOWN",
                f"Please wait {retry_after}s before requesting another verification email.",
                {"retry_after_seconds": retry_after},
            )

    await db.email_tokens.update_many(
        {"user_id": user_doc["_id"], "purpose": "verify_email", "used_at": None},
        {"$set": {"used_at": now}},
    )

    raw_token = generate_token(32)
    await db.email_tokens.insert_one(
        {
            "_id": f"etk_{uuid.uuid4().hex[:14]}",
            "user_id": user_doc["_id"],
            "token_hash": hash_token(raw_token),
            "purpose": "verify_email",
            "expires_at": now + timedelta(hours=_VERIFY_TTL_HOURS),
            "used_at": None,
            "created_at": now,
        }
    )

    verify_url = f"{cfg.app_base_url.rstrip('/')}/verify-email?token={raw_token}"
    delivery_status = await dispatch_email(
        db,
        to_email=norm_email,
        subject="Verify your QuoteAI email address",
        body=f"Verify your QuoteAI account by opening:\n{verify_url}",
        token=raw_token,
        purpose="verify_email",
        settings=cfg,
    )
    return {"sent": True, "email_delivery_status": delivery_status}


async def login_user(
    db: AsyncDatabase[dict[str, Any]],
    *,
    email: str,
    password: str,
    user_agent: str = "",
    client_ip: str = "local",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Authenticate user with Argon2id and create rotating session + JWT."""
    norm_email = _normalize_email(email)
    check_rate_limit(f"login:{client_ip}:{norm_email}", limit=15, window_seconds=60)

    user_doc = await db.users.find_one({"email": norm_email})
    if not user_doc or not verify_password(password, str(user_doc.get("password_hash", ""))):
        raise QuoteAIError(401, "INVALID_CREDENTIALS", "Invalid email or password.")

    memberships = await db.memberships.find(
        {"user_id": user_doc["_id"], "status": "active"}
    ).to_list(length=20)

    active_mem = memberships[0] if memberships else None
    org_id = str(active_mem["org_id"]) if active_mem else None
    roles = [Role(r) for r in active_mem.get("roles", [])] if active_mem else []
    role_version = int(active_mem.get("role_version", 1)) if active_mem else 1

    tokens = await _issue_session_tokens(
        db,
        user_doc=user_doc,
        org_id=org_id,
        roles=roles,
        role_version=role_version,
        user_agent=user_agent,
        settings=settings,
    )
    return {"user_doc": user_doc, "org_id": org_id, "roles": roles, "tokens": tokens}


async def refresh_session(
    db: AsyncDatabase[dict[str, Any]],
    *,
    refresh_token: str,
    requested_org_id: str | None = None,
    user_agent: str = "",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Rotate opaque refresh token; detect reuse and revoke entire token family."""
    if not refresh_token:
        raise QuoteAIError(401, "UNAUTHENTICATED", "Refresh token is required.")

    now = _utcnow()
    tok_hash = hash_token(refresh_token)
    session_doc = await db.sessions.find_one({"refresh_hash": tok_hash})
    if not session_doc:
        raise QuoteAIError(401, "INVALID_REFRESH_TOKEN", "Refresh token is invalid.")

    family_id = str(session_doc["family_id"])
    if session_doc.get("revoked_at") is not None:
        # Refresh token reuse detected: revoke entire session family immediately.
        await db.sessions.update_many(
            {"family_id": family_id, "revoked_at": None},
            {"$set": {"revoked_at": now}},
        )
        raise QuoteAIError(
            401, "SESSION_REVOKED", "Refresh token reuse detected. Please sign in again."
        )

    if _as_aware_utc(session_doc["expires_at"]) < now:
        raise QuoteAIError(401, "SESSION_EXPIRED", "Session expired. Please sign in again.")

    user_doc = await db.users.find_one({"_id": session_doc["user_id"]})
    if not user_doc:
        raise QuoteAIError(401, "USER_NOT_FOUND", "User account no longer exists.")

    pwd_changed_at = user_doc.get("password_changed_at")
    if pwd_changed_at is not None and _as_aware_utc(session_doc["created_at"]) < _as_aware_utc(
        pwd_changed_at
    ):
        await db.sessions.update_many(
            {"family_id": family_id, "revoked_at": None},
            {"$set": {"revoked_at": now}},
        )
        raise QuoteAIError(401, "SESSION_INVALIDATED", "Password was reset; please sign in again.")

    revoked = await db.sessions.find_one_and_update(
        {"_id": session_doc["_id"], "revoked_at": None},
        {"$set": {"revoked_at": now}},
        return_document=ReturnDocument.AFTER,
    )
    if not revoked:
        await db.sessions.update_many(
            {"family_id": family_id, "revoked_at": None},
            {"$set": {"revoked_at": now}},
        )
        raise QuoteAIError(401, "SESSION_REVOKED", "Session was already rotated or revoked.")

    target_org_id = requested_org_id or session_doc.get("org_id")
    roles: list[Role] = []
    role_version = 1
    if target_org_id:
        mem = await db.memberships.find_one(
            {"org_id": str(target_org_id), "user_id": user_doc["_id"], "status": "active"}
        )
        if not mem:
            if requested_org_id:
                raise QuoteAIError(
                    403, "MEMBERSHIP_REVOKED", "Workspace membership is not active."
                )
            # Fall back to another active workspace if removed from previous workspace
            other = await db.memberships.find_one(
                {"user_id": user_doc["_id"], "status": "active"}
            )
            if other:
                target_org_id = str(other["org_id"])
                roles = [Role(r) for r in other.get("roles", [])]
                role_version = int(other.get("role_version", 1))
            else:
                target_org_id = None
        else:
            target_org_id = str(target_org_id)
            roles = [Role(r) for r in mem.get("roles", [])]
            role_version = int(mem.get("role_version", 1))

    tokens = await _issue_session_tokens(
        db,
        user_doc=user_doc,
        org_id=target_org_id,
        roles=roles,
        role_version=role_version,
        family_id=family_id,
        user_agent=user_agent,
        settings=settings,
    )
    return {"user_doc": user_doc, "org_id": target_org_id, "roles": roles, "tokens": tokens}


async def logout_session(
    db: AsyncDatabase[dict[str, Any]],
    *,
    session_id: str | None,
    refresh_token: str | None = None,
) -> None:
    """Revoke active session on logout."""
    now = _utcnow()
    if session_id:
        await db.sessions.update_one(
            {"_id": session_id, "revoked_at": None},
            {"$set": {"revoked_at": now}},
        )
    if refresh_token:
        await db.sessions.update_one(
            {"refresh_hash": hash_token(refresh_token), "revoked_at": None},
            {"$set": {"revoked_at": now}},
        )


async def forgot_password(
    db: AsyncDatabase[dict[str, Any]],
    *,
    email: str,
    client_ip: str = "local",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Generate password reset token, invalidating all prior unused reset links."""
    cfg = settings or get_settings()
    norm_email = _normalize_email(email)
    check_rate_limit(f"forgot:{client_ip}:{norm_email}", limit=10, window_seconds=300)

    user_doc = await db.users.find_one({"email": norm_email})
    if not user_doc:
        return {"sent": True}

    now = _utcnow()
    # Invalidate prior unused reset tokens
    await db.email_tokens.update_many(
        {"user_id": user_doc["_id"], "purpose": "reset_password", "used_at": None},
        {"$set": {"used_at": now}},
    )

    raw_token = generate_token(32)
    await db.email_tokens.insert_one(
        {
            "_id": f"etk_{uuid.uuid4().hex[:14]}",
            "user_id": user_doc["_id"],
            "token_hash": hash_token(raw_token),
            "purpose": "reset_password",
            "expires_at": now + timedelta(hours=_RESET_TTL_HOURS),
            "used_at": None,
            "created_at": now,
        }
    )

    reset_url = f"{cfg.app_base_url.rstrip('/')}/reset-password?token={raw_token}"
    body_text = (
        f"Reset your QuoteAI password by opening:\n{reset_url}\n\n"
        f"This link expires in {_RESET_TTL_HOURS} hour."
    )
    delivery_status = await dispatch_email(
        db,
        to_email=norm_email,
        subject="Reset your QuoteAI password",
        body=body_text,
        token=raw_token,
        purpose="reset_password",
        settings=cfg,
    )
    out: dict[str, Any] = {
        "sent": True,
        "email_delivery_status": delivery_status,
        "setup_required": delivery_status == "setup_required",
    }
    if not cfg.is_production:
        out["dev_outbox"] = {
            "to_email": norm_email,
            "subject": "Reset your QuoteAI password",
            "body": body_text,
            "token": raw_token,
            "purpose": "reset_password",
            "created_at": now.isoformat(),
        }
    return out


async def reset_password(
    db: AsyncDatabase[dict[str, Any]],
    *,
    token: str,
    new_password: str,
) -> dict[str, Any]:
    """Reset password, consume token single-use, and revoke all prior sessions."""
    if not new_password.strip() or len(new_password) < 8:
        raise QuoteAIError(
            400, "WEAK_PASSWORD", "New password must be at least 8 non-empty characters."
        )

    now = _utcnow()
    tok_hash = hash_token(token.strip())
    tok_doc = await db.email_tokens.find_one({"token_hash": tok_hash, "purpose": "reset_password"})
    if not tok_doc:
        raise QuoteAIError(400, "INVALID_TOKEN", "Password reset token is invalid.")
    if tok_doc.get("used_at") is not None:
        raise QuoteAIError(400, "TOKEN_ALREADY_USED", "Password reset token has already been used.")
    if _as_aware_utc(tok_doc["expires_at"]) < now:
        raise QuoteAIError(400, "TOKEN_EXPIRED", "Password reset token has expired.")

    claimed = await db.email_tokens.find_one_and_update(
        {"_id": tok_doc["_id"], "used_at": None},
        {"$set": {"used_at": now}},
        return_document=ReturnDocument.AFTER,
    )
    if not claimed:
        raise QuoteAIError(400, "TOKEN_ALREADY_USED", "Password reset token has already been used.")

    user_id = str(tok_doc["user_id"])
    await db.email_tokens.update_many(
        {"user_id": user_id, "purpose": "reset_password", "used_at": None},
        {"$set": {"used_at": now}},
    )
    await db.users.update_one(
        {"_id": user_id},
        {"$set": {"password_hash": hash_password(new_password), "password_changed_at": now}},
    )
    await db.sessions.update_many(
        {"user_id": user_id, "revoked_at": None},
        {"$set": {"revoked_at": now}},
    )
    return {"reset": True}


async def get_me_payload(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
) -> dict[str, Any]:
    """Return AuthMeResponse compatible with frontend/src/types/api.ts."""
    if ctx.is_sample:
        org_doc = await db.organizations.find_one({"_id": ctx.org_id, "is_sample": True})
        ws = _serialize_workspace(org_doc)
        return {
            "user": {
                "id": ctx.user_id,
                "email": ctx.email,
                "full_name": ctx.full_name,
                "email_verified": True,
            },
            "workspace": ws,
            "workspaces": [ws] if ws else [],
            "roles": [r.value for r in ctx.roles],
            "can_download_exports": ctx.can_download_exports,
            "can_view_costs": ctx.can_view_costs(),
            "is_sample": True,
        }

    user_doc = await db.users.find_one({"_id": ctx.user_id})
    if not user_doc:
        raise QuoteAIError(401, "USER_NOT_FOUND", "User account no longer exists.")

    mems = await db.memberships.find({"user_id": ctx.user_id, "status": "active"}).to_list(length=50)
    org_ids = [m["org_id"] for m in mems]
    orgs = (
        await db.organizations.find({"_id": {"$in": org_ids}, "is_sample": {"$ne": True}}).to_list(
            length=50
        )
        if org_ids
        else []
    )
    workspaces = [w for w in (_serialize_workspace(o) for o in orgs) if w is not None]
    current_ws = next((w for w in workspaces if w["_id"] == ctx.org_id), None)

    return {
        "user": {
            "id": str(user_doc["_id"]),
            "email": str(user_doc["email"]),
            "full_name": str(user_doc.get("full_name", "")),
            "email_verified": bool(user_doc.get("email_verified", False)),
        },
        "workspace": current_ws,
        "workspaces": workspaces,
        "roles": [r.value for r in ctx.roles],
        "can_download_exports": ctx.can_download_exports,
        "can_view_costs": ctx.can_view_costs(),
        "is_sample": False,
    }


async def list_workspaces(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
) -> list[dict[str, Any]]:
    """List workspaces the caller belongs to (sample user sees only their sample workspace)."""
    if ctx.is_sample:
        org = await db.organizations.find_one({"_id": ctx.org_id, "is_sample": True})
        ws = _serialize_workspace(org)
        return [ws] if ws else []

    mems = await db.memberships.find({"user_id": ctx.user_id, "status": "active"}).to_list(length=50)
    org_ids = [m["org_id"] for m in mems]
    if not org_ids:
        return []
    orgs = await db.organizations.find(
        {"_id": {"$in": org_ids}, "is_sample": {"$ne": True}}
    ).to_list(length=50)
    return [w for w in (_serialize_workspace(o) for o in orgs) if w is not None]


async def create_workspace(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    payload: WorkspaceCreate,
    request_id: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Create a new workspace, assign caller as owner, and mint updated tokens."""
    if ctx.is_sample:
        raise QuoteAIError(403, "SAMPLE_ISOLATED", "Sample visitors cannot create workspaces.")

    now = _utcnow()
    org_id = f"org_{uuid.uuid4().hex[:14]}"
    prefix = re.sub(r"[^A-Z0-9]", "", payload.quote_prefix.strip().upper())[:12] or "QAI"
    org_doc = {
        "_id": org_id,
        "name": payload.name.strip(),
        "slug": _slugify(payload.name),
        "quote_prefix": prefix,
        "default_currency": payload.default_currency.strip().upper(),
        "timezone": payload.timezone.strip(),
        "validity_days": payload.validity_days,
        "address": "",
        "gstin": "",
        "contact_email": ctx.email,
        "contact_phone": "",
        "bank_details": "",
        "fulfilment_locations": ["Main Warehouse"],
        "standard_terms": list(_DEFAULT_TERMS),
        "logo_blob_key": None,
        "approval_policy": ApprovalPolicy().model_dump(),
        "tax_config": list(_DEFAULT_TAX_COMPONENTS),
        "is_sample": False,
        "retention_days": 365,
        "created_at": now,
    }
    await db.organizations.insert_one(org_doc)
    await db.memberships.insert_one(
        {
            "_id": f"mem_{uuid.uuid4().hex[:14]}",
            "org_id": org_id,
            "user_id": ctx.user_id,
            "roles": [Role.OWNER.value],
            "status": "active",
            "can_download_exports": True,
            "role_version": 1,
            "created_at": now,
        }
    )

    await db.sessions.update_one(
        {"_id": ctx.session_id, "user_id": ctx.user_id},
        {"$set": {"org_id": org_id}},
    )
    await record_audit_event(
        db,
        org_id=org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="workspace.created",
        record_type="organization",
        record_id=org_id,
        details={"name": org_doc["name"], "quote_prefix": prefix},
        request_id=request_id,
    )

    cfg = settings or get_settings()
    access_token = create_access_token(
        user_id=ctx.user_id,
        email=ctx.email,
        org_id=org_id,
        session_id=ctx.session_id,
        roles=[Role.OWNER.value],
        role_version=1,
        is_sample=False,
        settings=cfg,
    )
    csrf_token = sign_csrf(ctx.session_id, cfg)
    return {
        "workspace": _serialize_workspace(org_doc),
        "access_token": access_token,
        "csrf_token": csrf_token,
    }


async def update_workspace(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    payload: WorkspaceUpdate,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Update active workspace commercial settings, policy, or tax rules."""
    if not ctx.org_id:
        raise QuoteAIError(400, "WORKSPACE_REQUIRED", "Complete workspace onboarding first.")

    updates: dict[str, Any] = {}
    data = payload.model_dump(exclude_none=True)
    if "quote_prefix" in data:
        data["quote_prefix"] = (
            re.sub(r"[^A-Z0-9]", "", str(data["quote_prefix"]).upper())[:12] or "QAI"
        )
    if "default_currency" in data:
        data["default_currency"] = str(data["default_currency"]).strip().upper()
    if "tax_components" in data:
        updates["tax_config"] = data.pop("tax_components")
    if "approval_policy" in data:
        updates["approval_policy"] = data.pop("approval_policy")
    updates.update(data)

    if not updates:
        org_doc = await db.organizations.find_one({"_id": ctx.org_id})
        return _serialize_workspace(org_doc) or {}

    org_doc = await db.organizations.find_one_and_update(
        {"_id": ctx.org_id},
        {"$set": updates},
        return_document=ReturnDocument.AFTER,
    )
    if not org_doc:
        raise QuoteAIError(404, "WORKSPACE_NOT_FOUND", "Workspace not found.")

    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="workspace.updated",
        record_type="organization",
        record_id=ctx.org_id,
        details={"updated_fields": sorted(updates.keys())},
        request_id=request_id,
    )
    return _serialize_workspace(org_doc) or {}


async def upload_workspace_logo(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    filename: str,
    data: bytes,
    request_id: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Validate and store PNG/JPEG workspace logo in private storage."""
    if not ctx.org_id:
        raise QuoteAIError(400, "WORKSPACE_REQUIRED", "Complete workspace onboarding first.")
    cfg = settings or get_settings()
    _, content_type = detect_and_validate_upload(
        filename=filename,
        data=data,
        max_bytes=min(cfg.max_upload_bytes, 2 * 1024 * 1024),
        allow_logo_only=True,
    )
    ext = ".png" if content_type == "image/png" else ".jpg"
    key = f"{ctx.org_id}/branding/logo_{uuid.uuid4().hex[:8]}{ext}"
    storage = PrivateStorage(cfg)
    stored_key = await storage.put_bytes(key, data, content_type)
    org_doc = await db.organizations.find_one_and_update(
        {"_id": ctx.org_id},
        {"$set": {"logo_blob_key": stored_key}},
        return_document=ReturnDocument.AFTER,
    )
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="workspace.logo_updated",
        record_type="organization",
        record_id=ctx.org_id,
        details={"logo_blob_key": stored_key},
        request_id=request_id,
    )
    return _serialize_workspace(org_doc) or {}


async def list_members(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
) -> dict[str, Any]:
    """List workspace members and active invitations (sample session never leaks member records)."""
    if not ctx.org_id:
        raise QuoteAIError(400, "WORKSPACE_REQUIRED", "Complete workspace onboarding first.")
    if ctx.is_sample:
        return {
            "members": [
                {
                    "_id": "sample_mem_owner",
                    "user_id": ctx.user_id,
                    "email": ctx.email,
                    "full_name": ctx.full_name,
                    "roles": [Role.OWNER.value],
                    "status": "active",
                    "can_download_exports": True,
                }
            ],
            "invitations": [],
        }

    mems = await db.memberships.find({"org_id": ctx.org_id, "status": "active"}).to_list(length=200)
    user_ids = [m["user_id"] for m in mems]
    users = await db.users.find({"_id": {"$in": user_ids}}).to_list(length=200)
    user_map = {str(u["_id"]): u for u in users}

    members_out = []
    for m in mems:
        u = user_map.get(str(m["user_id"]), {})
        members_out.append(
            {
                "_id": str(m["_id"]),
                "user_id": str(m["user_id"]),
                "email": str(u.get("email", "")),
                "full_name": str(u.get("full_name", "")),
                "roles": list(m.get("roles", [])),
                "status": m.get("status", "active"),
                "can_download_exports": bool(m.get("can_download_exports", True)),
                "role_version": int(m.get("role_version", 1)),
            }
        )

    now = _utcnow()
    invites = await db.invitations.find(
        {
            "org_id": ctx.org_id,
            "accepted_at": None,
            "revoked_at": None,
            "expires_at": {"$gt": now},
        }
    ).to_list(length=100)
    invites_out = [
        {
            "_id": str(inv["_id"]),
            "email": inv["email"],
            "roles": list(inv.get("roles", [])),
            "can_download_exports": bool(inv.get("can_download_exports", True)),
            "expires_at": inv["expires_at"],
        }
        for inv in invites
    ]
    return {"members": members_out, "invitations": invites_out}


async def invite_member(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    payload: MemberInviteRequest,
    request_id: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Create a single-use expiring workspace invitation."""
    if ctx.is_sample:
        raise QuoteAIError(403, "SAMPLE_ISOLATED", "Sample visitors cannot invite members.")
    if not ctx.org_id:
        raise QuoteAIError(400, "WORKSPACE_REQUIRED", "Complete workspace onboarding first.")

    cfg = settings or get_settings()
    norm_email = _normalize_email(str(payload.email))
    now = _utcnow()
    raw_token = generate_token(32)
    invite_id = f"inv_{uuid.uuid4().hex[:14]}"
    roles = [r.value for r in payload.roles]

    await db.invitations.insert_one(
        {
            "_id": invite_id,
            "org_id": ctx.org_id,
            "email": norm_email,
            "roles": roles,
            "can_download_exports": payload.can_download_exports,
            "token_hash": hash_token(raw_token),
            "expires_at": now + timedelta(days=_INVITE_TTL_DAYS),
            "accepted_at": None,
            "revoked_at": None,
            "invited_by": ctx.user_id,
            "created_at": now,
        }
    )

    org = await db.organizations.find_one({"_id": ctx.org_id})
    org_name = org["name"] if org else "QuoteAI Workspace"
    accept_url = f"{cfg.app_base_url.rstrip('/')}/accept-invite?token={raw_token}"
    invite_body = (
        f"You have been invited to join {org_name} with role(s): {', '.join(roles)}.\n\n"
        f"Accept invite:\n{accept_url}\n\n"
        f"This invitation expires in {_INVITE_TTL_DAYS} days."
    )
    delivery_status = await dispatch_email(
        db,
        to_email=norm_email,
        subject=f"Invitation to join {org_name} on QuoteAI",
        body=invite_body,
        token=raw_token,
        purpose="invite",
        settings=cfg,
    )

    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="member.invited",
        record_type="invitation",
        record_id=invite_id,
        details={"email": norm_email, "roles": roles},
        request_id=request_id,
    )
    out: dict[str, Any] = {
        "invitation": {
            "_id": invite_id,
            "email": norm_email,
            "roles": roles,
            "can_download_exports": payload.can_download_exports,
            "expires_at": now + timedelta(days=_INVITE_TTL_DAYS),
        },
        "email_delivery_status": delivery_status,
    }
    if not cfg.is_production:
        out["dev_outbox"] = {
            "to_email": norm_email,
            "subject": f"Invitation to join {org_name} on QuoteAI",
            "body": invite_body,
            "token": raw_token,
            "purpose": "invite",
            "created_at": now.isoformat(),
        }
    return out


async def accept_invitation(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    token: str,
    request_id: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Accept single-use expiring workspace invitation for authenticated user."""
    if ctx.is_sample:
        raise QuoteAIError(403, "SAMPLE_ISOLATED", "Sign in with a real account to accept invites.")

    now = _utcnow()
    tok_hash = hash_token(token.strip())
    inv = await db.invitations.find_one({"token_hash": tok_hash})
    if not inv:
        raise QuoteAIError(400, "INVALID_INVITE", "Invitation token is invalid.")
    if inv.get("revoked_at") is not None:
        raise QuoteAIError(400, "INVITE_REVOKED", "Invitation has been revoked.")
    if inv.get("accepted_at") is not None:
        raise QuoteAIError(400, "INVITE_ALREADY_USED", "Invitation has already been accepted.")
    if _as_aware_utc(inv["expires_at"]) < now:
        raise QuoteAIError(400, "INVITE_EXPIRED", "Invitation has expired.")
    if _normalize_email(str(inv["email"])) != _normalize_email(ctx.email):
        raise QuoteAIError(
            403,
            "INVITE_EMAIL_MISMATCH",
            "Invitation was issued to a different email address.",
        )

    claimed = await db.invitations.find_one_and_update(
        {"_id": inv["_id"], "accepted_at": None, "revoked_at": None},
        {"$set": {"accepted_at": now}},
        return_document=ReturnDocument.AFTER,
    )
    if not claimed:
        raise QuoteAIError(400, "INVITE_ALREADY_USED", "Invitation has already been accepted.")

    org_id = str(inv["org_id"])
    roles_raw = list(inv.get("roles", [Role.VIEWER.value]))
    can_dl = bool(inv.get("can_download_exports", True))

    existing = await db.memberships.find_one({"org_id": org_id, "user_id": ctx.user_id})
    if existing:
        mem = await db.memberships.find_one_and_update(
            {"_id": existing["_id"]},
            {
                "$set": {
                    "roles": roles_raw,
                    "status": "active",
                    "can_download_exports": can_dl,
                },
                "$inc": {"role_version": 1},
            },
            return_document=ReturnDocument.AFTER,
        )
        role_version = int((mem or {}).get("role_version", 1))
    else:
        role_version = 1
        await db.memberships.insert_one(
            {
                "_id": f"mem_{uuid.uuid4().hex[:14]}",
                "org_id": org_id,
                "user_id": ctx.user_id,
                "roles": roles_raw,
                "status": "active",
                "can_download_exports": can_dl,
                "role_version": role_version,
                "created_at": now,
            }
        )

    await db.sessions.update_one(
        {"_id": ctx.session_id, "user_id": ctx.user_id},
        {"$set": {"org_id": org_id}},
    )
    await record_audit_event(
        db,
        org_id=org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="member.invite_accepted",
        record_type="membership",
        record_id=ctx.user_id,
        details={"roles": roles_raw, "invitation_id": str(inv["_id"])},
        request_id=request_id,
    )

    cfg = settings or get_settings()
    org_doc = await db.organizations.find_one({"_id": org_id})
    access_token = create_access_token(
        user_id=ctx.user_id,
        email=ctx.email,
        org_id=org_id,
        session_id=ctx.session_id,
        roles=roles_raw,
        role_version=role_version,
        is_sample=False,
        settings=cfg,
    )
    csrf_token = sign_csrf(ctx.session_id, cfg)
    return {
        "workspace": _serialize_workspace(org_doc),
        "roles": roles_raw,
        "access_token": access_token,
        "csrf_token": csrf_token,
    }


async def _find_member_in_org(
    db: AsyncDatabase[dict[str, Any]],
    org_id: str,
    member_id: str,
) -> dict[str, Any]:
    mem = await db.memberships.find_one(
        {
            "org_id": org_id,
            "status": "active",
            "$or": [{"_id": member_id}, {"user_id": member_id}],
        }
    )
    if not mem:
        raise QuoteAIError(404, "MEMBER_NOT_FOUND", "Workspace member not found.")
    return mem


async def _ensure_not_last_owner(
    db: AsyncDatabase[dict[str, Any]],
    org_id: str,
    target_mem: dict[str, Any],
    new_roles: list[str] | None,
) -> None:
    if Role.OWNER.value not in target_mem.get("roles", []):
        return
    if new_roles is not None and Role.OWNER.value in new_roles:
        return
    owner_count = await db.memberships.count_documents(
        {"org_id": org_id, "status": "active", "roles": Role.OWNER.value}
    )
    if owner_count <= 1:
        raise QuoteAIError(
            409,
            "LAST_OWNER_PROTECTED",
            "Cannot remove or demote the last remaining workspace owner.",
        )


async def update_member(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    member_id: str,
    payload: MemberUpdateRequest,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Update member roles or export permission; enforce last-owner & bump role_version."""
    if ctx.is_sample:
        raise QuoteAIError(403, "SAMPLE_ISOLATED", "Sample visitors cannot modify members.")
    if not ctx.org_id:
        raise QuoteAIError(400, "WORKSPACE_REQUIRED", "Complete workspace onboarding first.")

    target = await _find_member_in_org(db, ctx.org_id, member_id)
    new_roles = [r.value for r in payload.roles] if payload.roles is not None else None
    if new_roles is not None and not new_roles:
        raise QuoteAIError(400, "VALIDATION_ERROR", "Member must have at least one role.")

    await _ensure_not_last_owner(db, ctx.org_id, target, new_roles)

    set_fields: dict[str, Any] = {}
    if new_roles is not None:
        set_fields["roles"] = new_roles
    if payload.can_download_exports is not None:
        set_fields["can_download_exports"] = payload.can_download_exports

    updated = await db.memberships.find_one_and_update(
        {"_id": target["_id"]},
        {"$set": set_fields, "$inc": {"role_version": 1}},
        return_document=ReturnDocument.AFTER,
    )
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="member.updated",
        record_type="membership",
        record_id=str(target["_id"]),
        details={"target_user_id": target["user_id"], **set_fields},
        request_id=request_id,
    )
    return {
        "_id": str((updated or target)["_id"]),
        "user_id": str((updated or target)["user_id"]),
        "roles": list((updated or target).get("roles", [])),
        "can_download_exports": bool((updated or target).get("can_download_exports", True)),
        "role_version": int((updated or target).get("role_version", 1)),
    }


async def remove_member(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext,
    member_id: str,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Remove member from workspace, protect last owner, bump role_version & revoke sessions."""
    if ctx.is_sample:
        raise QuoteAIError(403, "SAMPLE_ISOLATED", "Sample visitors cannot remove members.")
    if not ctx.org_id:
        raise QuoteAIError(400, "WORKSPACE_REQUIRED", "Complete workspace onboarding first.")

    target = await _find_member_in_org(db, ctx.org_id, member_id)
    await _ensure_not_last_owner(db, ctx.org_id, target, None)

    now = _utcnow()
    await db.memberships.update_one(
        {"_id": target["_id"]},
        {"$set": {"status": "removed"}, "$inc": {"role_version": 1}},
    )
    await db.sessions.update_many(
        {"user_id": target["user_id"], "org_id": ctx.org_id, "revoked_at": None},
        {"$set": {"revoked_at": now}},
    )
    await record_audit_event(
        db,
        org_id=ctx.org_id,
        actor_id=ctx.user_id,
        actor_email=ctx.email,
        action="member.removed",
        record_type="membership",
        record_id=str(target["_id"]),
        details={"target_user_id": target["user_id"]},
        request_id=request_id,
    )
    return {"removed": True, "member_id": str(target["_id"])}


async def bootstrap_sample_session(
    db: AsyncDatabase[dict[str, Any]],
    *,
    existing_sample_org_id: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Bootstrap an isolated guest sample workspace and session tokens."""
    from backend.app.seeds.sample_data import ensure_sample_workspace

    cfg = settings or get_settings()
    if existing_sample_org_id:
        existing = await db.organizations.find_one(
            {"_id": existing_sample_org_id, "is_sample": True}
        )
        if existing:
            org_id = str(existing["_id"])
        else:
            org_id = f"org_sample_{uuid.uuid4().hex[:12]}"
            await ensure_sample_workspace(db, org_id=org_id, reset=False)
    else:
        org_id = f"org_sample_{uuid.uuid4().hex[:12]}"
        await ensure_sample_workspace(db, org_id=org_id, reset=False)

    org_doc = await db.organizations.find_one({"_id": org_id, "is_sample": True})
    rfq_doc = await db.rfqs.find_one({"org_id": org_id})
    quote_doc = await db.quotes.find_one({"org_id": org_id})
    sample_user_id = f"usr_sample_{org_id[-12:]}"
    session_id = f"ses_sample_{uuid.uuid4().hex[:14]}"
    access_token = create_access_token(
        user_id=sample_user_id,
        email="demo@kestrelfasteners.example",
        org_id=org_id,
        session_id=session_id,
        roles=[Role.OWNER.value],
        role_version=1,
        is_sample=True,
        settings=cfg,
    )
    refresh_token = generate_token(24)
    csrf_token = sign_csrf(session_id, cfg)
    return {
        "workspace": _serialize_workspace(org_doc),
        "rfq": rfq_doc,
        "quote": quote_doc,
        "fictional_buyer_reply": (
            "Fictional buyer reply (Sample): Line 2 please quote SS 316 per DIN 933 (200 pcs). "
            "Line 3 is SS 316, Hex Head DIN 933, M8 × 1.25 × 40 mm, 50 pcs/box (100 pcs total)."
        ),
        "walkthrough_steps": [
            "Compare SS 304 vs SS 316 candidates on Line 2 and inspect attribute mismatch evidence.",
            "Draft buyer clarification for Line 3 ('M8 x 40 SS bolts, 2 boxes') and apply the fictional buyer reply.",
            "Confirm quantities and create the quotation to inspect Decimal pricing, margin policy, and SAMPLE PDF.",
        ],
        "access_token": access_token,
        "refresh_token": refresh_token,
        "csrf_token": csrf_token,
        "is_sample": True,
    }


async def reset_sample_session(
    db: AsyncDatabase[dict[str, Any]],
    *,
    ctx: AuthContext | None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Reset the caller's isolated sample workspace back to factory sample state."""
    from backend.app.seeds.sample_data import ensure_sample_workspace

    if ctx and ctx.is_sample and ctx.org_id:
        org_doc = await db.organizations.find_one({"_id": ctx.org_id, "is_sample": True})
        if not org_doc:
            raise QuoteAIError(403, "SAMPLE_ISOLATED", "Target workspace is not a sample workspace.")
        await ensure_sample_workspace(db, org_id=ctx.org_id, reset=True)
        return await bootstrap_sample_session(
            db, existing_sample_org_id=ctx.org_id, settings=settings
        )

    return await bootstrap_sample_session(db, existing_sample_org_id=None, settings=settings)
