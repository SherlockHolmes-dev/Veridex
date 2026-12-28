"""Authentication, password hashing, JWT verification, and plan constants."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from fastapi import Depends, HTTPException, Request, status
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from veridex_api.config import Settings, get_settings
from veridex_api.db import EmailOutbox, Profile, get_engine_and_sessionmaker

PLAN_LIMITS: dict[str, dict[str, Any]] = {
    "free": {
        "label": "Free",
        "price_monthly_usd": 0,
        "monthly_run_limit": 1,
        "row_limit": 50,
        "pdf_export": False,
        "csv_export": True,
        "comparison": False,
        "policy_sets": False,
        "all_six_checks": True,
    },
    "starter": {
        "label": "Starter",
        "price_monthly_usd": 49,
        "monthly_run_limit": 20,
        "row_limit": 500,
        "pdf_export": True,
        "csv_export": True,
        "comparison": True,
        "policy_sets": False,
        "all_six_checks": True,
    },
    "team": {
        "label": "Team",
        "price_monthly_usd": 199,
        # Monthly volume intentionally unset pending sponsor confirmation
        "monthly_run_limit": 500,
        "row_limit": 500,
        "pdf_export": True,
        "csv_export": True,
        "comparison": True,
        "policy_sets": True,
        "all_six_checks": True,
    },
    "sponsor_test": {
        "label": "Sponsor Test",
        "price_monthly_usd": 0,
        "monthly_run_limit": 1000,
        "row_limit": 500,
        "pdf_export": True,
        "csv_export": True,
        "comparison": True,
        "policy_sets": True,
        "all_six_checks": True,
    },
}

_PBKDF2_ITERATIONS = 260_000


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    if not stored_hash:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return False
    try:
        iterations = int(parts[1])
        salt = bytes.fromhex(parts[2])
        expected = bytes.fromhex(parts[3])
    except ValueError:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


def create_access_token(profile: Profile, settings: Settings) -> str:
    now = datetime.now(timezone.utc)
    exp = now + timedelta(seconds=settings.veridex_access_token_ttl_seconds)
    payload = {
        "sub": profile.id,
        "email": profile.email,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "iss": "veridex-local-auth",
    }
    return jwt.encode(payload, settings.veridex_jwt_secret, algorithm="HS256")


def deliver_local_email(
    db: Session, settings: Settings, to_email: str, subject: str, body_text: str, kind: str
) -> None:
    """Persist email to local test inbox table + file for dev inspection (no raw user case data)."""
    entry = EmailOutbox(to_email=to_email, subject=subject, body_text=body_text, kind=kind)
    db.add(entry)
    os.makedirs(settings.veridex_mailbox_dir, exist_ok=True)
    safe_name = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{kind}_{secrets.token_hex(4)}.txt"
    path = os.path.join(settings.veridex_mailbox_dir, safe_name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"From: {settings.smtp_from_email}\nTo: {to_email}\nSubject: {subject}\n\n{body_text}\n")


def get_db(settings: Settings = Depends(get_settings)):
    _, factory = get_engine_and_sessionmaker(settings.database_url)
    db = factory()
    try:
        yield db
    finally:
        db.close()


def _verify_supabase_token(token: str, settings: Settings) -> dict[str, Any]:
    if not settings.supabase_url or not settings.supabase_anon_key:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Supabase auth is enabled but SUPABASE_URL / SUPABASE_ANON_KEY are missing.",
        )
    resp = httpx.get(
        f"{settings.supabase_url.rstrip('/')}/auth/v1/user",
        headers={
            "Authorization": f"Bearer {token}",
            "apikey": settings.supabase_anon_key,
        },
        timeout=10.0,
    )
    if resp.status_code != 200:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token.")
    return resp.json()


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Profile:
    auth_header = request.headers.get("Authorization", "")
    token = ""
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
    if not token:
        token = request.cookies.get("veridex_token", "").strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required."
        )

    if settings.veridex_auth_backend == "supabase":
        supa_user = _verify_supabase_token(token, settings)
        uid = str(supa_user["id"])
        email = str(supa_user.get("email", "")).lower()
        profile = db.get(Profile, uid)
        if profile is None:
            limits = PLAN_LIMITS["free"]
            profile = Profile(
                id=uid,
                email=email,
                display_name=email.split("@")[0] if email else "User",
                plan="free",
                is_operator=email in settings.operator_emails_set(),
                email_verified=bool(supa_user.get("email_confirmed_at")),
                monthly_run_limit=limits["monthly_run_limit"],
                row_limit=limits["row_limit"],
            )
            db.add(profile)
            db.commit()
            db.refresh(profile)
        return profile

    try:
        payload = jwt.decode(
            token,
            settings.veridex_jwt_secret,
            algorithms=["HS256"],
            issuer="veridex-local-auth",
        )
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session token."
        ) from exc

    uid = str(payload.get("sub", ""))
    profile = db.get(Profile, uid)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Account not found."
        )
    return profile


def require_operator(user: Profile = Depends(get_current_user)) -> Profile:
    if not user.is_operator:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operator access required for usage diagnostics.",
        )
    return user
