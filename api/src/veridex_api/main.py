"""Veridex FastAPI application serving /api/v1 and built React frontend on one origin."""

from __future__ import annotations

import json
import logging
import os
import secrets
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.responses import Response as RawResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from veridex_api import VERBATIM_DISCLAIMER, __version__
from veridex_api.config import Settings, get_settings, resolve_web_dist
from veridex_api.db import (
    AuditEvent,
    CaseRow,
    CheckResult,
    CostEvent,
    EmailOutbox,
    Job,
    PolicyRuleRow,
    PolicySet,
    Profile,
    QuotaReservation,
    Run,
    init_db,
    new_id,
    utcnow,
)
from veridex_api.evaluator.pipeline import compute_config_fingerprint
from veridex_api.evaluator.providers import DemoFixtureProvider, get_provider
from veridex_api.queue import is_worker_stale, purge_expired_runs
from veridex_api.report import (
    CHECK_LABELS,
    CHECK_ORDER,
    compute_report_summary,
    export_results_csv,
    render_report_html,
    render_report_pdf,
)
from veridex_api.security import (
    PLAN_LIMITS,
    create_access_token,
    deliver_local_email,
    get_current_user,
    get_db,
    hash_password,
    require_operator,
    verify_password,
)
from veridex_api.storage import StorageClient
from veridex_api.validators import (
    hash_policy_rules,
    normalize_policy_rules,
    parse_policy_file,
    validate_case_upload,
)

logger = logging.getLogger("veridex.api")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [veridex-api] %(message)s")

# Simple in-process rate limiter (no Redis required)
_rate_buckets: dict[str, list[float]] = defaultdict(list)


def _check_rate_limit(key: str, limit: int = 120, window_sec: float = 60.0) -> None:
    now = time.monotonic()
    bucket = _rate_buckets[key]
    cutoff = now - window_sec
    _rate_buckets[key] = [t for t in bucket if t > cutoff]
    if len(_rate_buckets[key]) >= limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Wait a moment and retry.",
        )
    _rate_buckets[key].append(now)


def _quota_month(dt: datetime | None = None) -> str:
    d = dt or utcnow()
    return d.strftime("%Y-%m")


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _serialize_profile(user: Profile) -> dict[str, Any]:
    plan_info = PLAN_LIMITS.get(user.plan, PLAN_LIMITS["free"])
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "plan": user.plan,
        "plan_label": plan_info["label"],
        "is_operator": user.is_operator,
        "email_verified": user.email_verified,
        "monthly_run_limit": user.monthly_run_limit,
        "row_limit": user.row_limit,
        "features": {
            "pdf_export": plan_info["pdf_export"],
            "csv_export": plan_info["csv_export"],
            "comparison": plan_info["comparison"],
            "policy_sets": plan_info["policy_sets"],
            "all_six_checks": plan_info["all_six_checks"],
        },
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


def _check_run_not_expired(run: Run) -> None:
    exp = _ensure_utc(run.expires_at)
    if exp is not None and exp <= utcnow():
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This evaluation expired after 30 days from original upload. Upload a fresh file to evaluate again.",
        )


def _get_owned_run(db: Session, run_id: str, user: Profile, allow_expired: bool = False) -> Run:
    run = db.get(Run, run_id)
    if run is None or run.deleted_at is not None or run.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
    if not allow_expired:
        _check_run_not_expired(run)
    return run


def _serialize_check_result(r: CheckResult) -> dict[str, Any]:
    return {
        "id": r.id,
        "check_name": r.check_name,
        "check_version": r.check_version,
        "unit": r.unit,
        "unit_key": r.unit_key,
        "case_ids": r.case_ids_json or [],
        "repeat_group": r.repeat_group,
        "segment": r.segment,
        "rule_id": r.rule_id,
        "status": r.status,
        "score": r.score,
        "threshold": r.threshold,
        "reason": r.reason,
        "evidence": r.evidence_json or {},
    }


def _build_run_summary_dict(db: Session, run: Run) -> dict[str, Any]:
    results_rows = db.execute(select(CheckResult).where(CheckResult.run_id == run.id)).scalars().all()
    results = [_serialize_check_result(r) for r in results_rows]
    thresholds = (run.settings_json or {}).get("thresholds") or {}
    prior = run.report_summary_json or {}
    return compute_report_summary(
        run_id=run.id,
        title=run.title,
        is_demo=run.is_demo,
        model_mode=run.model_mode,
        row_count=run.row_count,
        check_results=results,
        thresholds=thresholds,
        monthly_volume=run.monthly_volume,
        cost_per_error_usd=run.cost_per_error_usd,
        contradiction_meta=prior.get("contradiction_meta"),
        disparity_meta=prior.get("disparity_meta"),
    )


def _usage_this_month(db: Session, owner_id: str, month: str) -> int:
    return int(
        db.execute(
            select(func.count(QuotaReservation.id)).where(
                QuotaReservation.owner_id == owner_id,
                QuotaReservation.quota_month == month,
            )
        ).scalar_one()
    )


# ---------------------------------------------------------------------------
# Request Schemas
# ---------------------------------------------------------------------------

class SignupRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=200)
    display_name: str = Field(default="", max_length=200)


class LoginRequest(BaseModel):
    email: str
    password: str


class VerifyEmailRequest(BaseModel):
    token: str


class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(min_length=8, max_length=200)


class ExposureUpdateRequest(BaseModel):
    monthly_volume: int | None = Field(default=None, ge=0, le=100_000_000)
    cost_per_error_usd: float | None = Field(default=None, ge=0, le=1_000_000)


class PolicySetCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=1000)
    rules: list[dict[str, Any]] = Field(default_factory=list)


class SimulatePlanRequest(BaseModel):
    plan: str


class DeleteAccountDataRequest(BaseModel):
    confirmation: str


# ---------------------------------------------------------------------------
# App Factory
# ---------------------------------------------------------------------------

def create_app() -> FastAPI:
    settings = get_settings()
    init_db(settings.database_url)

    app = FastAPI(
        title="Veridex API",
        description=(
            "Intelligent Decision Reliability and Accountability Lab — "
            "Self-service acceptance testing for text Q&A assistants (ChiEAC)."
        ),
        version=__version__,
        openapi_url="/api/openapi.json",
        docs_url="/api/docs",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins_list(),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
    )

    @app.middleware("http")
    async def security_headers_and_redacted_log(request: Request, call_next):
        t0 = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        # Never log bodies or query strings that could carry sensitive data
        if request.url.path.startswith("/api/"):
            logger.info(
                "http method=%s path=%s status=%d latency_ms=%.1f",
                request.method,
                request.url.path,
                response.status_code,
                elapsed_ms,
            )
        return response

    # ----------------- Health -----------------
    @app.get("/health", tags=["system"])
    @app.get("/api/health", tags=["system"])
    def health(
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        worker_status = is_worker_stale(db, cfg.veridex_worker_stale_seconds)
        return {
            "status": "ok",
            "app": cfg.veridex_app_name,
            "version": __version__,
            "env": cfg.veridex_env,
            "database_engine": cfg.db_engine_kind(),
            "auth_backend": cfg.veridex_auth_backend,
            "storage_backend": cfg.veridex_storage_backend,
            "model_mode": cfg.veridex_model_mode,
            "is_demo_mode": cfg.veridex_model_mode == "demo_fixture",
            "external_spend_cap_usd": 0.0,
            "worker": worker_status,
            "warnings": (
                ["Worker heartbeat is stale or offline. Start the worker process to process queued jobs."]
                if worker_status["stale"]
                else []
            ),
        }

    # ----------------- Public Info -----------------
    @app.get("/api/v1/methods", tags=["public"])
    def get_methods(cfg: Settings = Depends(get_settings)) -> dict[str, Any]:
        artifact_path = _repo_root() / "validation" / "latest_metrics.json"
        measured: dict[str, Any] | None = None
        if artifact_path.is_file():
            try:
                measured = json.loads(artifact_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                measured = None
        return {
            "status": measured.get("status", "Pending validation") if measured else "Pending validation",
            "disclaimer": VERBATIM_DISCLAIMER,
            "thresholds": cfg.default_thresholds(),
            "grade_bands": [
                {"grade": "A", "min_pct": 90},
                {"grade": "B", "min_pct": 80},
                {"grade": "C", "min_pct": 70},
                {"grade": "D", "min_pct": 60},
                {"grade": "F", "min_pct": 0},
            ],
            "checks": [
                {"id": cid, "label": CHECK_LABELS[cid]} for cid in CHECK_ORDER
            ],
            "validation_artifact": measured or {
                "status": "Pending validation",
                "note": "No live model run against human-reviewed held-out references has been published yet. Missing validation blocks launch.",
                "checks": {cid: {"status": "Pending validation", "sample_count": 0, "agreement": None, "false_pass_rate": None, "false_fail_rate": None} for cid in CHECK_ORDER},
            },
            "frameworks": [
                {
                    "name": "NIST AI Risk Management Framework (AI RMF)",
                    "url": "https://www.nist.gov/itl/ai-risk-management-framework",
                    "relevance": "Structures risk measurement, transparency, and accountability reporting for deployed Q&A assistants.",
                },
                {
                    "name": "OWASP Top 10 for LLM Applications",
                    "url": "https://genai.owasp.org/",
                    "relevance": "Guides prompt-injection defenses (untrusted data fencing), sensitive information disclosure checks, and overreliance warnings.",
                },
                {
                    "name": "OWASP Top 10 Web Application Security",
                    "url": "https://owasp.org/www-project-top-ten/",
                    "relevance": "Guides access control, server-side validation, formula-injection safety, CSRF/CORS allowlists, and secret handling.",
                },
            ],
        }

    @app.get("/api/v1/pricing", tags=["public"])
    def get_pricing(cfg: Settings = Depends(get_settings)) -> dict[str, Any]:
        return {
            "note": "These prices describe future customer plans only. Veridex itself is built with $0 in new software, API, and hosting charges.",
            "sandbox_only": True,
            "local_simulation_enabled": cfg.veridex_enable_local_checkout_simulation,
            "disclaimer": VERBATIM_DISCLAIMER,
            "plans": [
                {
                    "id": "free",
                    "name": "Free",
                    "price_display": "$0",
                    "cadence": "per UTC calendar month",
                    "limits": "1 run/month · up to 50 rows · on-screen report & CSV export",
                    "note": "A 50-row file cannot support two disjoint 30-row segments for disparity review.",
                    "stripe_test_link": None,
                },
                {
                    "id": "starter",
                    "name": "Starter",
                    "price_display": "$49",
                    "cadence": "per month",
                    "limits": "Up to 500 rows per run · all 6 checks · PDF, CSV, and run comparison",
                    "note": "Sandbox test link only when configured. No live payments enabled.",
                    "stripe_test_link": cfg.stripe_test_link_starter or None,
                },
                {
                    "id": "team",
                    "name": "Team",
                    "price_display": "$199",
                    "cadence": "per month",
                    "limits": "Starter features · higher monthly volume (to be confirmed by ChiEAC) · saved policy sets · priority support",
                    "note": "Single-user workspace (no multi-user team roles or SSO).",
                    "stripe_test_link": cfg.stripe_test_link_team or None,
                },
            ],
            "addons": [
                {"name": "Usage packs (per 1,000 rows across runs)", "price_display": "Price unset — sponsor decision pending"},
                {"name": "One-time facilitated acceptance audit", "price_display": "By inquiry — price unset"},
            ],
        }

    # ----------------- Samples -----------------
    _sample_files = {
        "clean.csv": ("text/csv", "clean.csv — 12 clean synthetic Q&A rows with expected answers, context, and repeat groups"),
        "planted_errors.json": ("application/json", "planted_errors.json — rows with wrong dates, unsupported claims, contradictions, and policy issues"),
        "missing_columns.xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "missing_columns.xlsx — valid XLSX missing optional columns to demonstrate partial eligibility"),
        "policy_example.csv": ("text/csv", "policy_example.csv — sample rules covering literal, safe pattern, and natural-language human referral"),
        "acceptance_deadline.csv": ("text/csv", "acceptance_deadline.csv — May 1 vs May 15 deadline contradiction acceptance test"),
        "acceptance_exposure.csv": ("text/csv", "acceptance_exposure.csv — 40-row overlapping failure exposure test (2/40 × 2,000 × $12 = $1,200)"),
        "acceptance_disparity.csv": ("text/csv", "acceptance_disparity.csv — 89-row segment gap test (27/30 vs 21/30 + 29 excluded)"),
    }

    @app.get("/api/v1/samples", tags=["public"])
    def list_samples() -> dict[str, Any]:
        samples_dir = _repo_root() / "samples"
        items = []
        for name, (mime, desc) in _sample_files.items():
            path = samples_dir / name
            if path.is_file():
                items.append({"filename": name, "mime_type": mime, "description": desc, "size_bytes": path.stat().st_size})
        return {"samples": items}

    @app.get("/api/v1/samples/{filename}", tags=["public"])
    def download_sample(filename: str):
        if filename not in _sample_files:
            raise HTTPException(status_code=404, detail="Sample file not found.")
        path = _repo_root() / "samples" / filename
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Sample file not yet generated.")
        mime, _ = _sample_files[filename]
        return FileResponse(path, media_type=mime, filename=filename)

    # ----------------- Auth -----------------
    @app.post("/api/v1/auth/signup", tags=["auth"])
    def signup(
        payload: SignupRequest,
        request: Request,
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        _check_rate_limit(f"signup:{request.client.host if request.client else 'unknown'}", limit=20)
        email = payload.email.strip().lower()
        if "@" not in email or "." not in email.split("@")[-1]:
            raise HTTPException(status_code=400, detail="Enter a valid email address.")
        existing = db.execute(select(Profile).where(Profile.email == email)).scalar_one_or_none()
        if existing is not None:
            raise HTTPException(status_code=409, detail="An account with this email already exists.")

        verify_token = secrets.token_urlsafe(24)
        limits = PLAN_LIMITS["free"]
        profile = Profile(
            id=new_id(),
            email=email,
            password_hash=hash_password(payload.password),
            display_name=payload.display_name.strip() or email.split("@")[0],
            plan="free",
            is_operator=email in cfg.operator_emails_set(),
            email_verified=False,
            email_verification_token=verify_token,
            monthly_run_limit=limits["monthly_run_limit"],
            row_limit=limits["row_limit"],
        )
        db.add(profile)
        deliver_local_email(
            db,
            cfg,
            to_email=email,
            subject="Confirm your Veridex email",
            body_text=(
                f"Welcome to Veridex.\n\nUse this verification token to confirm your email address:\n\n{verify_token}\n\n"
                "Veridex never skips email verification in hosted deployments."
            ),
            kind="verify_email",
        )
        db.add(AuditEvent(actor_id=profile.id, action="signup", target_type="profile", target_id=profile.id))
        db.commit()
        db.refresh(profile)
        return {
            "user": _serialize_profile(profile),
            "message": "Account created. Check the confirmation email (or local test inbox in development) to verify your email.",
            "verification_required": True,
        }

    @app.post("/api/v1/auth/verify-email", tags=["auth"])
    def verify_email(payload: VerifyEmailRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
        profile = db.execute(
            select(Profile).where(Profile.email_verification_token == payload.token.strip())
        ).scalar_one_or_none()
        if profile is None:
            raise HTTPException(status_code=400, detail="Invalid or already-used verification token.")
        profile.email_verified = True
        profile.email_verification_token = None
        db.commit()
        return {"verified": True, "email": profile.email}

    @app.post("/api/v1/auth/login", tags=["auth"])
    def login(
        payload: LoginRequest,
        request: Request,
        response: Response,
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        _check_rate_limit(f"login:{request.client.host if request.client else 'unknown'}", limit=30)
        email = payload.email.strip().lower()
        profile = db.execute(select(Profile).where(Profile.email == email)).scalar_one_or_none()
        if profile is None or not verify_password(payload.password, profile.password_hash):
            raise HTTPException(status_code=401, detail="Invalid email or password.")
        if cfg.veridex_env.lower() == "production" and not profile.email_verified:
            raise HTTPException(
                status_code=403,
                detail="Verify your email address before signing in.",
            )
        token = create_access_token(profile, cfg)
        response.set_cookie(
            key="veridex_token",
            value=token,
            httponly=True,
            samesite="lax",
            secure=(cfg.veridex_env.lower() == "production"),
            max_age=cfg.veridex_access_token_ttl_seconds,
        )
        return {
            "access_token": token,
            "token_type": "bearer",
            "user": _serialize_profile(profile),
            "email_verified": profile.email_verified,
        }

    @app.post("/api/v1/auth/logout", tags=["auth"])
    def logout(response: Response) -> dict[str, Any]:
        response.delete_cookie("veridex_token")
        return {"logged_out": True}

    @app.post("/api/v1/auth/forgot-password", tags=["auth"])
    def forgot_password(
        payload: ForgotPasswordRequest,
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        email = payload.email.strip().lower()
        profile = db.execute(select(Profile).where(Profile.email == email)).scalar_one_or_none()
        if profile is not None:
            reset_token = secrets.token_urlsafe(24)
            profile.password_reset_token = reset_token
            profile.password_reset_expires_at = utcnow() + timedelta(hours=1)
            deliver_local_email(
                db,
                cfg,
                to_email=email,
                subject="Reset your Veridex password",
                body_text=f"Use this reset token within 1 hour:\n\n{reset_token}\n",
                kind="password_reset",
            )
            db.commit()
        return {"message": "If an account exists for that email, a reset link/token has been sent."}

    @app.post("/api/v1/auth/reset-password", tags=["auth"])
    def reset_password(payload: ResetPasswordRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
        profile = db.execute(
            select(Profile).where(Profile.password_reset_token == payload.token.strip())
        ).scalar_one_or_none()
        if profile is None:
            raise HTTPException(status_code=400, detail="Invalid or expired reset token.")
        exp = _ensure_utc(profile.password_reset_expires_at)
        if exp is None or exp < utcnow():
            raise HTTPException(status_code=400, detail="Reset token has expired.")
        profile.password_hash = hash_password(payload.new_password)
        profile.password_reset_token = None
        profile.password_reset_expires_at = None
        db.commit()
        return {"reset": True}

    @app.get("/api/v1/auth/me", tags=["auth"])
    def me(
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        month = _quota_month()
        used = _usage_this_month(db, user.id, month)
        return {
            "user": _serialize_profile(user),
            "quota": {
                "month": month,
                "runs_used": used,
                "runs_limit": user.monthly_run_limit,
                "runs_remaining": max(0, user.monthly_run_limit - used),
                "row_limit": user.row_limit,
            },
        }

    @app.get("/api/v1/auth/test-inbox", tags=["auth"])
    def local_test_inbox(
        email: str | None = Query(default=None),
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        if cfg.veridex_env.lower() == "production":
            raise HTTPException(status_code=404, detail="Test inbox disabled in production.")
        stmt = select(EmailOutbox).order_by(EmailOutbox.created_at.desc()).limit(25)
        if email:
            stmt = stmt.where(EmailOutbox.to_email == email.strip().lower())
        rows = db.execute(stmt).scalars().all()
        return {
            "messages": [
                {
                    "id": m.id,
                    "to_email": m.to_email,
                    "subject": m.subject,
                    "kind": m.kind,
                    "body_text": m.body_text,
                    "created_at": m.created_at.isoformat() if m.created_at else None,
                }
                for m in rows
            ]
        }

    # ----------------- Validation & Runs -----------------
    def _parse_rules_inputs(
        policy_rules_json: str,
        policy_file: UploadFile | None,
        policy_file_bytes: bytes | None,
        cfg: Settings,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
        combined: list[dict[str, Any]] = []
        rule_errors: list[dict[str, Any]] = []
        if policy_rules_json.strip():
            try:
                raw_list = json.loads(policy_rules_json)
                if not isinstance(raw_list, list):
                    raise ValueError("policy_rules_json must be a JSON array.")
                parsed, errs = normalize_policy_rules(raw_list)
                combined.extend(parsed)
                rule_errors.extend(e.to_dict() for e in errs)
            except Exception as exc:
                rule_errors.append({"row": None, "column": "policy", "message": f"Invalid policy rules JSON: {exc}"})
        if policy_file is not None and policy_file_bytes:
            parsed, errs, _ = parse_policy_file(policy_file.filename or "policy.csv", policy_file_bytes, cfg)
            combined.extend(parsed)
            rule_errors.extend(e.to_dict() for e in errs)
        # Re-check uniqueness across combined rules
        if combined and not rule_errors:
            deduped, errs = normalize_policy_rules(combined)
            if errs:
                rule_errors.extend(e.to_dict() for e in errs)
            else:
                combined = deduped
        return combined, rule_errors, hash_policy_rules(combined) if combined else ""

    @app.post("/api/v1/runs/validate", tags=["runs"])
    async def validate_upload(
        file: UploadFile = File(...),
        policy_rules_json: str = Form(default=""),
        policy_file: UploadFile | None = File(default=None),
        user: Profile = Depends(get_current_user),
        cfg: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        raw = await file.read()
        policy_bytes = await policy_file.read() if policy_file is not None else None
        rules, rule_errors, policy_sha = _parse_rules_inputs(policy_rules_json, policy_file, policy_bytes, cfg)
        parsed = validate_case_upload(
            file.filename or "upload.csv",
            raw,
            cfg,
            plan_row_limit=user.row_limit,
            rules=rules,
        )
        all_errors = [e.to_dict() for e in parsed.errors] + rule_errors
        return {
            "valid": len(all_errors) == 0,
            "file_format": parsed.file_format,
            "sha256": parsed.sha256,
            "policy_sha256": policy_sha,
            "row_count": len(parsed.cases),
            "policy_count": len(rules),
            "columns_present": parsed.columns_present,
            "columns_missing": parsed.columns_missing,
            "errors": all_errors,
            "pii_warnings": parsed.pii_warnings,
            "eligibility": parsed.eligibility,
            "notes": parsed.notes,
            "preview_rows": parsed.cases[:5],
            "parsed_rules": rules,
        }

    @app.post("/api/v1/runs", status_code=status.HTTP_202_ACCEPTED, tags=["runs"])
    async def create_run(
        file: UploadFile = File(...),
        title: str = Form(default=""),
        policy_rules_json: str = Form(default=""),
        policy_file: UploadFile | None = File(default=None),
        monthly_volume: str = Form(default=""),
        cost_per_error_usd: str = Form(default=""),
        pii_acknowledged: bool = Form(default=False),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        # Idempotency check — duplicate click / retry returns existing run without extra quota charge
        idem_key = (idempotency_key or "").strip() or None
        if idem_key:
            existing = db.execute(
                select(Run).where(Run.owner_id == user.id, Run.idempotency_key == idem_key)
            ).scalar_one_or_none()
            if existing is not None:
                return {
                    "id": existing.id,
                    "status": existing.status,
                    "is_demo": existing.is_demo,
                    "quota_consumed": existing.quota_consumed,
                    "deduplicated": True,
                }

        raw = await file.read()
        policy_bytes = await policy_file.read() if policy_file is not None else None
        rules, rule_errors, policy_sha = _parse_rules_inputs(policy_rules_json, policy_file, policy_bytes, cfg)
        parsed = validate_case_upload(
            file.filename or "upload.csv",
            raw,
            cfg,
            plan_row_limit=user.row_limit,
            rules=rules,
        )
        all_errors = [e.to_dict() for e in parsed.errors] + rule_errors
        if all_errors:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"message": "Upload validation failed.", "errors": all_errors},
            )

        # Pause for PII correction or explicit false-positive review
        if parsed.pii_warnings and not pii_acknowledged:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "PII_WARNING_REVIEW_REQUIRED",
                    "message": "Possible personal data detected. Remove identifiers or confirm false-positive review before submitting.",
                    "pii_warnings": parsed.pii_warnings,
                },
            )

        # Parse optional exposure inputs
        vol_val: int | None = None
        if monthly_volume.strip() != "":
            try:
                vol_val = int(monthly_volume.strip())
                if vol_val < 0:
                    raise ValueError()
            except ValueError:
                raise HTTPException(status_code=400, detail="monthly_volume must be a nonnegative integer.")
        cost_val: float | None = None
        if cost_per_error_usd.strip() != "":
            try:
                cost_val = float(cost_per_error_usd.strip())
                if cost_val < 0:
                    raise ValueError()
            except ValueError:
                raise HTTPException(status_code=400, detail="cost_per_error_usd must be a nonnegative number.")

        any_testable = bool(parsed.eligibility.get("any_testable", False))
        month = _quota_month()

        # Check daily host job cap
        day_start = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        today_jobs = int(
            db.execute(select(func.count(Job.id)).where(Job.created_at >= day_start)).scalar_one()
        )
        if today_jobs >= cfg.veridex_daily_job_cap:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Daily host job cap ({cfg.veridex_daily_job_cap}) reached. Try again tomorrow.",
            )

        # Atomic quota reservation (skip quota when nothing is testable!)
        run_id = new_id()
        quota_consumed = False
        if any_testable:
            # Lock profile row on Postgres to prevent concurrent oversubscription
            prof_stmt = select(Profile).where(Profile.id == user.id)
            if db.bind is not None and db.bind.dialect.name == "postgresql":
                prof_stmt = prof_stmt.with_for_update()
            locked_prof = db.execute(prof_stmt).scalar_one()
            used = _usage_this_month(db, locked_prof.id, month)
            if used >= locked_prof.monthly_run_limit:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "code": "QUOTA_EXHAUSTED",
                        "message": f"Monthly quota reached ({used}/{locked_prof.monthly_run_limit} run(s) used for {month}).",
                    },
                )
            res_key = idem_key or f"run-{run_id}"
            db.add(
                QuotaReservation(
                    owner_id=user.id,
                    quota_month=month,
                    idempotency_key=res_key,
                    run_id=None,
                    row_count=len(parsed.cases),
                )
            )
            quota_consumed = True

        storage = StorageClient(cfg)
        storage_path = storage.put_bytes(user.id, run_id, file.filename or "upload.csv", raw)
        policy_storage_path = None
        if policy_file is not None and policy_bytes:
            policy_storage_path = storage.put_bytes(
                user.id, run_id, policy_file.filename or "policy.csv", policy_bytes
            )

        provider_meta = DemoFixtureProvider() if cfg.veridex_model_mode == "demo_fixture" else get_provider(cfg)
        thresholds = cfg.default_thresholds()
        fingerprint = compute_config_fingerprint(
            thresholds=thresholds,
            model_mode=cfg.veridex_model_mode,
            judge_model_id=provider_meta.judge_model_id,
            embedding_model_id=provider_meta.embedding_model_id,
            policy_sha256=policy_sha,
            input_sha256=parsed.sha256,
        )

        now = utcnow()
        expires_at = now + timedelta(days=cfg.veridex_retention_days)
        run_status = "queued" if any_testable else "awaiting_review"

        run = Run(
            id=run_id,
            owner_id=user.id,
            title=(title.strip() or Path(file.filename or "Evaluation").stem)[:240],
            source_filename=os.path.basename(file.filename or "upload.csv")[:260],
            file_format=parsed.file_format,
            storage_path=storage_path,
            policy_storage_path=policy_storage_path,
            input_sha256=parsed.sha256,
            policy_sha256=policy_sha,
            config_fingerprint=fingerprint,
            status=run_status,
            model_mode=cfg.veridex_model_mode,
            is_demo=(cfg.veridex_model_mode == "demo_fixture"),
            row_count=len(parsed.cases),
            policy_count=len(rules),
            eligible_checks_json=parsed.eligibility,
            pii_warnings_json=parsed.pii_warnings,
            pii_acknowledged=pii_acknowledged,
            monthly_volume=vol_val,
            cost_per_error_usd=cost_val,
            settings_json={"thresholds": thresholds, "notes": parsed.notes},
            idempotency_key=idem_key,
            quota_month=month if quota_consumed else None,
            quota_consumed=quota_consumed,
            original_uploaded_at=now,
            expires_at=expires_at,
        )
        db.add(run)
        db.flush()

        for c in parsed.cases:
            db.add(
                CaseRow(
                    run_id=run_id,
                    owner_id=user.id,
                    row_index=c["row_index"],
                    case_id=c["case_id"],
                    prompt=c["prompt"],
                    response=c["response"],
                    expected_answer=c["expected_answer"],
                    context=c["context"],
                    repeat_group=c["repeat_group"],
                    segment=c["segment"],
                    outcome=c["outcome"],
                )
            )
        for rule in rules:
            db.add(
                PolicyRuleRow(
                    run_id=run_id,
                    owner_id=user.id,
                    rule_id=rule["rule_id"],
                    rule_type=rule["type"],
                    rule_text=rule["rule"],
                    rule_mode=rule["mode"],
                    scope=rule["scope"],
                )
            )

        if any_testable:
            db.add(
                Job(
                    run_id=run_id,
                    owner_id=user.id,
                    status="queued",
                    stage="queued",
                    completed_units=0,
                    total_units=max(1, len(parsed.cases) * 5),
                )
            )
            if quota_consumed:
                res = db.execute(
                    select(QuotaReservation).where(
                        QuotaReservation.owner_id == user.id,
                        QuotaReservation.idempotency_key == (idem_key or f"run-{run_id}"),
                    )
                ).scalar_one_or_none()
                if res:
                    res.run_id = run_id

        db.add(
            AuditEvent(
                actor_id=user.id,
                action="run_created",
                target_type="run",
                target_id=run_id,
                metadata_json={"rows": len(parsed.cases), "testable": any_testable, "is_demo": run.is_demo},
            )
        )
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            if idem_key:
                existing = db.execute(
                    select(Run).where(Run.owner_id == user.id, Run.idempotency_key == idem_key)
                ).scalar_one_or_none()
                if existing is not None:
                    return {"id": existing.id, "status": existing.status, "deduplicated": True}
            raise HTTPException(status_code=409, detail="Duplicate submission conflict.")

        return {
            "id": run_id,
            "status": run_status,
            "is_demo": run.is_demo,
            "model_mode": run.model_mode,
            "row_count": run.row_count,
            "policy_count": run.policy_count,
            "quota_consumed": quota_consumed,
            "eligibility": parsed.eligibility,
            "notes": parsed.notes,
            "expires_at": expires_at.isoformat(),
        }

    @app.get("/api/v1/runs", tags=["runs"])
    def list_runs(
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        now = utcnow()
        runs = db.execute(
            select(Run)
            .where(Run.owner_id == user.id, Run.deleted_at.is_(None), Run.expires_at > now)
            .order_by(Run.created_at.desc())
        ).scalars().all()
        items = []
        for r in runs:
            summary = r.report_summary_json or {}
            grade = (summary.get("grade") or {}).get("letter")
            items.append(
                {
                    "id": r.id,
                    "title": r.title,
                    "source_filename": r.source_filename,
                    "status": r.status,
                    "is_demo": r.is_demo,
                    "row_count": r.row_count,
                    "policy_count": r.policy_count,
                    "grade": grade,
                    "contributing_check_count": summary.get("contributing_check_count", 0),
                    "parent_run_id": r.parent_run_id,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                    "expires_at": r.expires_at.isoformat() if r.expires_at else None,
                    "eligible_checks": r.eligible_checks_json or {},
                }
            )
        return {"runs": items}

    @app.get("/api/v1/runs/{run_id}", tags=["runs"])
    def get_run(
        run_id: str,
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        run = _get_owned_run(db, run_id, user)
        job = db.execute(select(Job).where(Job.run_id == run.id)).scalar_one_or_none()
        return {
            "id": run.id,
            "title": run.title,
            "source_filename": run.source_filename,
            "file_format": run.file_format,
            "status": run.status,
            "is_demo": run.is_demo,
            "model_mode": run.model_mode,
            "row_count": run.row_count,
            "policy_count": run.policy_count,
            "parent_run_id": run.parent_run_id,
            "input_sha256": run.input_sha256,
            "policy_sha256": run.policy_sha256,
            "config_fingerprint": run.config_fingerprint,
            "monthly_volume": run.monthly_volume,
            "cost_per_error_usd": run.cost_per_error_usd,
            "eligible_checks": run.eligible_checks_json or {},
            "pii_warnings": run.pii_warnings_json or [],
            "settings": run.settings_json or {},
            "manifest": run.manifest_json or {},
            "error_message": run.error_message,
            "original_uploaded_at": run.original_uploaded_at.isoformat() if run.original_uploaded_at else None,
            "expires_at": run.expires_at.isoformat() if run.expires_at else None,
            "created_at": run.created_at.isoformat() if run.created_at else None,
            "completed_at": run.completed_at.isoformat() if run.completed_at else None,
            "job": (
                {
                    "status": job.status,
                    "stage": job.stage,
                    "completed_units": job.completed_units,
                    "total_units": job.total_units,
                    "attempt_count": job.attempt_count,
                    "last_error": job.last_error,
                }
                if job
                else None
            ),
        }

    @app.get("/api/v1/runs/{run_id}/progress", tags=["runs"])
    def get_run_progress(
        run_id: str,
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        run = _get_owned_run(db, run_id, user)
        job = db.execute(select(Job).where(Job.run_id == run.id)).scalar_one_or_none()
        worker = is_worker_stale(db, cfg.veridex_worker_stale_seconds)
        return {
            "run_id": run.id,
            "run_status": run.status,
            "stage": job.stage if job else run.status,
            "completed_units": job.completed_units if job else 0,
            "total_units": job.total_units if job else 0,
            "attempt_count": job.attempt_count if job else 0,
            "last_error": job.last_error if job else run.error_message,
            "worker": worker,
        }

    @app.get("/api/v1/runs/{run_id}/results", tags=["runs"])
    def get_run_results(
        run_id: str,
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        run = _get_owned_run(db, run_id, user)
        summary = _build_run_summary_dict(db, run)
        summary["manifest"] = run.manifest_json or {}
        summary["config_fingerprint"] = run.config_fingerprint
        summary["expires_at"] = run.expires_at.isoformat() if run.expires_at else None
        summary["original_uploaded_at"] = run.original_uploaded_at.isoformat() if run.original_uploaded_at else None
        summary["parent_run_id"] = run.parent_run_id
        summary["notes"] = (run.settings_json or {}).get("notes", [])
        return summary

    @app.patch("/api/v1/runs/{run_id}/exposure", tags=["runs"])
    def update_run_exposure(
        run_id: str,
        payload: ExposureUpdateRequest,
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        run = _get_owned_run(db, run_id, user)
        run.monthly_volume = payload.monthly_volume
        run.cost_per_error_usd = payload.cost_per_error_usd
        summary = _build_run_summary_dict(db, run)
        run.report_summary_json = summary
        db.commit()
        return {"exposure": summary["exposure"]}

    @app.get("/api/v1/runs/{run_id}/evidence", tags=["runs"])
    def get_run_evidence(
        run_id: str,
        check_name: str | None = Query(default=None),
        result_status: str | None = Query(default=None, alias="status"),
        q: str | None = Query(default=None),
        case_id: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        run = _get_owned_run(db, run_id, user)
        stmt = select(CheckResult).where(CheckResult.run_id == run.id)
        if check_name:
            stmt = stmt.where(CheckResult.check_name == check_name)
        if result_status:
            stmt = stmt.where(CheckResult.status == result_status)
        rows = db.execute(stmt.order_by(CheckResult.check_name, CheckResult.unit_key)).scalars().all()

        cases = db.execute(select(CaseRow).where(CaseRow.run_id == run.id)).scalars().all()
        case_map = {
            c.case_id: {
                "case_id": c.case_id,
                "prompt": c.prompt,
                "response": c.response,
                "expected_answer": c.expected_answer,
                "context": c.context,
                "repeat_group": c.repeat_group,
                "segment": c.segment,
                "outcome": c.outcome,
            }
            for c in cases
        }
        rules = db.execute(select(PolicyRuleRow).where(PolicyRuleRow.run_id == run.id)).scalars().all()
        rule_map = {
            r.rule_id: {"rule_id": r.rule_id, "type": r.rule_type, "rule": r.rule_text, "mode": r.rule_mode, "scope": r.scope}
            for r in rules
        }

        query_low = (q or "").strip().lower()
        cid_filter = (case_id or "").strip()
        items: list[dict[str, Any]] = []
        for r in rows:
            cids = [str(x) for x in (r.case_ids_json or [])]
            if cid_filter and cid_filter not in cids:
                continue
            linked_cases = [case_map[cid] for cid in cids if cid in case_map]
            if query_low:
                haystack = " ".join(
                    [r.reason or "", r.unit_key or "", r.rule_id or ""]
                    + [f"{lc['case_id']} {lc['prompt']} {lc['response']}" for lc in linked_cases]
                ).lower()
                if query_low not in haystack:
                    continue
            item = _serialize_check_result(r)
            item["cases"] = linked_cases
            if r.rule_id and r.rule_id in rule_map:
                item["policy_rule"] = rule_map[r.rule_id]
            items.append(item)
            if len(items) >= limit:
                break

        return {"total_returned": len(items), "items": items, "disclaimer": VERBATIM_DISCLAIMER}

    @app.post("/api/v1/runs/{run_id}/rerun", status_code=status.HTTP_202_ACCEPTED, tags=["runs"])
    def rerun_evaluation(
        run_id: str,
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        orig = _get_owned_run(db, run_id, user)
        if not (orig.eligible_checks_json or {}).get("any_testable", False):
            raise HTTPException(
                status_code=400,
                detail="Original run has no testable checks. Upload a revised file instead.",
            )

        new_run_id = new_id()
        now = utcnow()
        # Re-run NEVER resets the 30-day retention expiry!
        new_run = Run(
            id=new_run_id,
            owner_id=user.id,
            parent_run_id=orig.id,
            title=f"{orig.title} (re-run)",
            source_filename=orig.source_filename,
            file_format=orig.file_format,
            storage_path=None,  # Shares immutable case rows copied below; original deletion stays clean
            policy_storage_path=None,
            input_sha256=orig.input_sha256,
            policy_sha256=orig.policy_sha256,
            config_fingerprint=orig.config_fingerprint,
            status="queued",
            model_mode=cfg.veridex_model_mode,
            is_demo=(cfg.veridex_model_mode == "demo_fixture"),
            row_count=orig.row_count,
            policy_count=orig.policy_count,
            eligible_checks_json=orig.eligible_checks_json,
            pii_warnings_json=orig.pii_warnings_json,
            pii_acknowledged=orig.pii_acknowledged,
            monthly_volume=orig.monthly_volume,
            cost_per_error_usd=orig.cost_per_error_usd,
            settings_json=orig.settings_json,
            original_uploaded_at=orig.original_uploaded_at,
            expires_at=orig.expires_at,
            created_at=now,
        )
        db.add(new_run)
        db.flush()

        for c in db.execute(select(CaseRow).where(CaseRow.run_id == orig.id)).scalars().all():
            db.add(
                CaseRow(
                    run_id=new_run_id,
                    owner_id=user.id,
                    row_index=c.row_index,
                    case_id=c.case_id,
                    prompt=c.prompt,
                    response=c.response,
                    expected_answer=c.expected_answer,
                    context=c.context,
                    repeat_group=c.repeat_group,
                    segment=c.segment,
                    outcome=c.outcome,
                )
            )
        for pr in db.execute(select(PolicyRuleRow).where(PolicyRuleRow.run_id == orig.id)).scalars().all():
            db.add(
                PolicyRuleRow(
                    run_id=new_run_id,
                    owner_id=user.id,
                    rule_id=pr.rule_id,
                    rule_type=pr.rule_type,
                    rule_text=pr.rule_text,
                    rule_mode=pr.rule_mode,
                    scope=pr.scope,
                )
            )
        db.add(
            Job(
                run_id=new_run_id,
                owner_id=user.id,
                status="queued",
                stage="queued",
                completed_units=0,
                total_units=max(1, orig.row_count * 5),
            )
        )
        db.commit()
        return {
            "id": new_run_id,
            "parent_run_id": orig.id,
            "status": "queued",
            "expires_at": new_run.expires_at.isoformat(),
        }

    @app.get("/api/v1/runs/{run_id}/export/csv", tags=["exports"])
    def export_run_csv(
        run_id: str,
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
    ):
        run = _get_owned_run(db, run_id, user)
        rows = db.execute(
            select(CheckResult).where(CheckResult.run_id == run.id).order_by(CheckResult.check_name, CheckResult.unit_key)
        ).scalars().all()
        csv_bytes = export_results_csv(run.title, run.is_demo, [_serialize_check_result(r) for r in rows])
        return RawResponse(
            content=csv_bytes,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="veridex-{run.id[:8]}.csv"'},
        )

    @app.get("/api/v1/runs/{run_id}/export/html", tags=["exports"])
    def export_run_html(
        run_id: str,
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
    ):
        run = _get_owned_run(db, run_id, user)
        summary = _build_run_summary_dict(db, run)
        return HTMLResponse(content=render_report_html(summary))

    @app.get("/api/v1/runs/{run_id}/export/pdf", tags=["exports"])
    def export_run_pdf(
        run_id: str,
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
    ):
        run = _get_owned_run(db, run_id, user)
        plan_info = PLAN_LIMITS.get(user.plan, PLAN_LIMITS["free"])
        if not plan_info["pdf_export"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="PDF export is included in Starter, Team, and Sponsor Test plans. Use CSV or printable HTML on Free.",
            )
        summary = _build_run_summary_dict(db, run)
        pdf_bytes, err = render_report_pdf(summary)
        if pdf_bytes is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=err or "PDF generation unavailable.",
            )
        return RawResponse(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="veridex-{run.id[:8]}.pdf"'},
        )

    @app.delete("/api/v1/runs/{run_id}", tags=["runs"])
    def delete_run(
        run_id: str,
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        run = _get_owned_run(db, run_id, user, allow_expired=True)
        storage = StorageClient(cfg)
        storage.delete_object(run.storage_path)
        storage.delete_object(run.policy_storage_path)
        job = db.execute(select(Job).where(Job.run_id == run.id)).scalar_one_or_none()
        if job and job.status in ("queued", "running"):
            job.status = "cancelled"
            job.stage = "cancelled"
        db.delete(run)
        db.add(AuditEvent(actor_id=user.id, action="run_deleted", target_type="run", target_id=run_id))
        db.commit()
        return {"deleted": True, "id": run_id}

    # ----------------- Comparison -----------------
    @app.get("/api/v1/compare", tags=["runs"])
    def compare_runs(
        left_id: str = Query(...),
        right_id: str = Query(...),
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        left = _get_owned_run(db, left_id, user)
        right = _get_owned_run(db, right_id, user)

        left_cases = {c.case_id: c for c in db.execute(select(CaseRow).where(CaseRow.run_id == left.id)).scalars().all()}
        right_cases = {c.case_id: c for c in db.execute(select(CaseRow).where(CaseRow.run_id == right.id)).scalars().all()}

        def _row_status_map(run_id: str) -> dict[str, dict[str, str]]:
            out: dict[str, dict[str, str]] = defaultdict(dict)
            res = db.execute(select(CheckResult).where(CheckResult.run_id == run_id, CheckResult.unit == "row")).scalars().all()
            for r in res:
                if r.case_ids_json:
                    out[str(r.case_ids_json[0])][r.check_name] = r.status
            return out

        ls = _row_status_map(left.id)
        rs = _row_status_map(right.id)

        all_cids = sorted(set(left_cases.keys()) | set(right_cases.keys()))
        categories = {"fixed": [], "new_failure": [], "unchanged": [], "unmatched": [], "changed_input": []}
        details = []

        for cid in all_cids:
            lc = left_cases.get(cid)
            rc = right_cases.get(cid)
            if lc is None or rc is None:
                categories["unmatched"].append(cid)
                details.append({"case_id": cid, "bucket": "unmatched", "left_present": lc is not None, "right_present": rc is not None})
                continue
            input_changed = (lc.prompt != rc.prompt) or (lc.response != rc.response) or (lc.expected_answer != rc.expected_answer)
            left_failed = any(v == "fail" for v in ls.get(cid, {}).values())
            right_failed = any(v == "fail" for v in rs.get(cid, {}).values())
            if input_changed:
                bucket = "changed_input"
            elif left_failed and not right_failed:
                bucket = "fixed"
            elif not left_failed and right_failed:
                bucket = "new_failure"
            else:
                bucket = "unchanged"
            categories[bucket].append(cid)
            details.append(
                {
                    "case_id": cid,
                    "bucket": bucket,
                    "left_checks": ls.get(cid, {}),
                    "right_checks": rs.get(cid, {}),
                    "input_changed": input_changed,
                }
            )

        lm = left.manifest_json or {}
        rm = right.manifest_json or {}
        config_diff = {
            "fingerprint_match": left.config_fingerprint == right.config_fingerprint,
            "model_drift": (lm.get("judge_model_id") != rm.get("judge_model_id"))
            or (lm.get("embedding_model_id") != rm.get("embedding_model_id")),
            "left_model": lm.get("judge_model_id"),
            "right_model": rm.get("judge_model_id"),
            "left_thresholds": (left.settings_json or {}).get("thresholds"),
            "right_thresholds": (right.settings_json or {}).get("thresholds"),
        }

        return {
            "left": {"id": left.id, "title": left.title, "row_count": left.row_count, "is_demo": left.is_demo},
            "right": {"id": right.id, "title": right.title, "row_count": right.row_count, "is_demo": right.is_demo},
            "counts": {k: len(v) for k, v in categories.items()},
            "config_diff": config_diff,
            "details": details,
        }

    # ----------------- Policy Sets -----------------
    @app.get("/api/v1/policy-sets", tags=["policies"])
    def list_policy_sets(
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        sets = db.execute(
            select(PolicySet).where(PolicySet.owner_id == user.id).order_by(PolicySet.created_at.desc())
        ).scalars().all()
        return {
            "policy_sets": [
                {
                    "id": s.id,
                    "name": s.name,
                    "description": s.description,
                    "rules": s.rules_json,
                    "created_at": s.created_at.isoformat() if s.created_at else None,
                }
                for s in sets
            ]
        }

    @app.post("/api/v1/policy-sets", status_code=201, tags=["policies"])
    def create_policy_set(
        payload: PolicySetCreateRequest,
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        rules, errs = normalize_policy_rules(payload.rules)
        if errs:
            raise HTTPException(
                status_code=422,
                detail={"message": "Invalid policy rules.", "errors": [e.to_dict() for e in errs]},
            )
        ps = PolicySet(
            owner_id=user.id,
            name=payload.name.strip(),
            description=payload.description.strip(),
            rules_json=rules,
        )
        db.add(ps)
        db.commit()
        db.refresh(ps)
        return {"id": ps.id, "name": ps.name, "description": ps.description, "rules": ps.rules_json}

    @app.delete("/api/v1/policy-sets/{policy_set_id}", tags=["policies"])
    def delete_policy_set(
        policy_set_id: str,
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        ps = db.get(PolicySet, policy_set_id)
        if ps is None or ps.owner_id != user.id:
            raise HTTPException(status_code=404, detail="Policy set not found.")
        db.delete(ps)
        db.commit()
        return {"deleted": True}

    # ----------------- Local Checkout Simulation (NO LIVE PAYMENTS) -----------------
    @app.post("/api/v1/billing/simulate-plan", tags=["billing"])
    def simulate_plan_change(
        payload: SimulatePlanRequest,
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        if cfg.veridex_env.lower() == "production" or not cfg.veridex_enable_local_checkout_simulation:
            raise HTTPException(
                status_code=403,
                detail="Local checkout simulation is disabled in production. Use ChiEAC Stripe sandbox links only.",
            )
        plan_key = payload.plan.strip().lower()
        if plan_key not in PLAN_LIMITS:
            raise HTTPException(status_code=400, detail="Unknown plan.")
        limits = PLAN_LIMITS[plan_key]
        user.plan = plan_key
        user.monthly_run_limit = limits["monthly_run_limit"]
        user.row_limit = limits["row_limit"]
        db.add(
            AuditEvent(
                actor_id=user.id,
                action="local_plan_simulation",
                target_type="profile",
                target_id=user.id,
                metadata_json={"simulated_plan": plan_key, "real_payment": False},
            )
        )
        db.commit()
        return {
            "simulated": True,
            "notice": "LOCAL UI SIMULATION ONLY — No card charged, no live payment processed.",
            "user": _serialize_profile(user),
        }

    # ----------------- Delete My Data -----------------
    @app.delete("/api/v1/account/data", tags=["privacy"])
    def delete_my_data(
        payload: DeleteAccountDataRequest,
        user: Profile = Depends(get_current_user),
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        if payload.confirmation.strip().upper() != "DELETE MY DATA":
            raise HTTPException(
                status_code=400,
                detail="Type DELETE MY DATA exactly to confirm permanent deletion of all uploads, results, and policy sets.",
            )
        storage = StorageClient(cfg)
        runs = db.execute(select(Run).where(Run.owner_id == user.id)).scalars().all()
        deleted_runs = 0
        for run in runs:
            storage.delete_object(run.storage_path)
            storage.delete_object(run.policy_storage_path)
            job = db.execute(select(Job).where(Job.run_id == run.id)).scalar_one_or_none()
            if job:
                job.status = "cancelled"
                job.stage = "deleted"
                job.lease_owner = None
                job.lease_expires_at = None
            db.delete(run)
            deleted_runs += 1
        db.execute(delete(PolicySet).where(PolicySet.owner_id == user.id))
        db.add(
            AuditEvent(
                actor_id=user.id,
                action="user_deleted_all_data",
                target_type="profile",
                target_id=user.id,
                metadata_json={"runs_deleted": deleted_runs},
            )
        )
        db.commit()
        return {
            "deleted": True,
            "runs_deleted": deleted_runs,
            "retained_metadata": "Only your account record and non-content deletion audit timestamp remain. Encrypted backups expire on their normal rotation schedule.",
        }

    # ----------------- Restricted Operator Usage Screen -----------------
    @app.get("/api/v1/operator/usage", tags=["operator"])
    def operator_usage(
        _operator: Profile = Depends(require_operator),
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        events = db.execute(select(CostEvent).order_by(CostEvent.created_at.desc()).limit(200)).scalars().all()
        by_run: dict[str, dict[str, Any]] = {}
        total_external_usd = 0.0
        for ev in events:
            total_external_usd += float(ev.external_fee_usd or 0.0)
            entry = by_run.setdefault(
                ev.run_id,
                {
                    "run_id": ev.run_id,
                    "calls": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "latency_ms": 0.0,
                    "compute_seconds": 0.0,
                    "external_fee_usd": 0.0,
                    "is_demo": ev.is_demo,
                    "models": set(),
                },
            )
            entry["calls"] += 1
            entry["input_tokens"] += ev.input_tokens or 0
            entry["output_tokens"] += ev.output_tokens or 0
            entry["latency_ms"] = round(entry["latency_ms"] + (ev.latency_ms or 0.0), 2)
            entry["compute_seconds"] = round(entry["compute_seconds"] + (ev.compute_seconds or 0.0), 4)
            entry["external_fee_usd"] = round(entry["external_fee_usd"] + (ev.external_fee_usd or 0.0), 6)
            entry["models"].add(ev.model_id)

        run_rows = [
            {**v, "models": sorted(v["models"])} for v in by_run.values()
        ]
        purged = purge_expired_runs(db, StorageClient(cfg))
        return {
            "external_spend_cap_usd": 0.0,
            "total_external_fee_usd": round(total_external_usd, 6),
            "daily_job_cap": cfg.veridex_daily_job_cap,
            "model_mode": cfg.veridex_model_mode,
            "worker": is_worker_stale(db, cfg.veridex_worker_stale_seconds),
            "expired_runs_purged_now": purged,
            "runs": run_rows,
            "note": "No raw prompt, response, or policy text is stored or displayed in operator usage logs.",
        }

    # ----------------- Serve Built React SPA (Single Origin) -----------------
    web_dist = resolve_web_dist(settings)
    if web_dist:
        assets_dir = os.path.join(web_dist, "assets")
        if os.path.isdir(assets_dir):
            app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="API endpoint not found.")
            candidate = os.path.join(web_dist, full_path)
            if full_path and os.path.isfile(candidate):
                return FileResponse(candidate)
            return FileResponse(os.path.join(web_dist, "index.html"))
    else:
        @app.get("/", include_in_schema=False)
        def root_notice() -> dict[str, Any]:
            return {
                "app": "Veridex",
                "subtitle": "Intelligent Decision Reliability and Accountability Lab",
                "tagline": "Know whether your intelligent systems deserve your trust.",
                "api_docs": "/api/docs",
                "health": "/health",
                "web_status": "Frontend not built yet. Run `npm --prefix web run build`.",
            }

    return app


app = create_app()
