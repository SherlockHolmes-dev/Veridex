"""Centralized configuration and provisional defaults for Veridex."""

from __future__ import annotations

import ipaddress
import os
from functools import lru_cache
from urllib.parse import urlparse

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _is_loopback_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").strip().lower()
    if host in ("localhost", "127.0.0.1", "::1", "host.docker.internal"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    veridex_env: str = Field(default="development")
    veridex_app_name: str = Field(default="Veridex")
    veridex_public_origin: str = Field(default="http://127.0.0.1:8000")
    veridex_allowed_origins: str = Field(
        default="http://127.0.0.1:8000,http://localhost:5173,http://127.0.0.1:5173"
    )
    veridex_web_dist: str = Field(default="")

    database_url: str = Field(default="sqlite:///./data/veridex.db")

    veridex_storage_backend: str = Field(default="local")
    veridex_local_storage_dir: str = Field(default="./data/storage")
    supabase_url: str = Field(default="")
    supabase_anon_key: str = Field(default="")
    supabase_service_role_key: str = Field(default="")
    supabase_storage_bucket: str = Field(default="veridex-private")

    veridex_auth_backend: str = Field(default="local")
    veridex_jwt_secret: str = Field(default="dev-only-insecure-secret-change-in-production-00000000")
    veridex_access_token_ttl_seconds: int = Field(default=86400)
    veridex_mailbox_dir: str = Field(default="./data/mailbox")

    # local | demo_fixture (demo_fixture BLOCKED when veridex_env == production)
    veridex_model_mode: str = Field(default="demo_fixture")

    # Local Ollama (loopback only, OLLAMA_NO_CLOUD=1 enforced on server)
    ollama_base_url: str = Field(default="http://127.0.0.1:11434")
    ollama_model: str = Field(default="qwen3:4b-instruct")
    ollama_model_revision: str = Field(default="")
    ollama_model_digest: str = Field(default="")
    ollama_timeout_seconds: float = Field(default=45.0)
    ollama_temperature: float = Field(default=0.0)

    # Local Sentence Transformers
    embedding_model_name: str = Field(default="intfloat/multilingual-e5-small")
    embedding_model_path: str = Field(default="./models/multilingual-e5-small")
    embedding_model_revision: str = Field(default="")
    embedding_offline_only: bool = Field(default=True)

    # Upload & safety caps
    veridex_max_upload_bytes: int = Field(default=5 * 1024 * 1024)
    veridex_max_decompressed_bytes: int = Field(default=25 * 1024 * 1024)
    veridex_max_cell_chars: int = Field(default=8000)
    veridex_global_max_rows: int = Field(default=500)
    veridex_retention_days: int = Field(default=30)

    # Provisional evaluation defaults (centralized & documented on Methods)
    veridex_threshold_accuracy: float = Field(default=0.80)
    veridex_threshold_faithfulness: float = Field(default=1.00)
    veridex_threshold_consistency: float = Field(default=0.85)
    veridex_threshold_disparity_pp: float = Field(default=10.0)
    veridex_min_segment_rows: int = Field(default=30)
    veridex_contradiction_pair_cap: int = Field(default=10)
    veridex_contradiction_seed: int = Field(default=42)

    # Hard $0 external spend guardrails
    veridex_external_spend_cap_usd: float = Field(default=0.0)
    veridex_worker_id: str = Field(default="worker-local-1")
    veridex_worker_poll_seconds: float = Field(default=1.0)
    veridex_worker_lease_seconds: int = Field(default=120)
    veridex_worker_stale_seconds: int = Field(default=90)
    veridex_daily_job_cap: int = Field(default=50)
    veridex_max_run_duration_seconds: int = Field(default=900)
    veridex_max_tokens_per_run: int = Field(default=500_000)

    # Operator & Stripe sandbox placeholders
    veridex_operator_emails: str = Field(default="operator@chieac.example")
    stripe_test_link_starter: str = Field(default="")
    stripe_test_link_team: str = Field(default="")
    veridex_enable_local_checkout_simulation: bool = Field(default=True)
    smtp_from_email: str = Field(default="noreply@example.org")

    @field_validator("veridex_model_mode")
    @classmethod
    def validate_model_mode(cls, v: str) -> str:
        norm = v.strip().lower()
        if norm not in ("local", "demo_fixture"):
            raise ValueError("VERIDEX_MODEL_MODE must be 'local' or 'demo_fixture'")
        return norm

    @field_validator("ollama_base_url")
    @classmethod
    def validate_ollama_loopback(cls, v: str) -> str:
        if not _is_loopback_url(v):
            raise ValueError(
                "OLLAMA_BASE_URL must be a loopback address (127.0.0.1, ::1, or localhost). "
                "External/remote inference URLs are strictly prohibited."
            )
        return v.rstrip("/")

    @field_validator("veridex_external_spend_cap_usd")
    @classmethod
    def validate_zero_external_spend(cls, v: float) -> float:
        if v != 0.0:
            raise ValueError("VERIDEX_EXTERNAL_SPEND_CAP_USD must be 0.00 under FREE TOOLS ONLY.")
        return 0.0

    def allowed_origins_list(self) -> list[str]:
        return [o.strip() for o in self.veridex_allowed_origins.split(",") if o.strip()]

    def operator_emails_set(self) -> set[str]:
        return {e.strip().lower() for e in self.veridex_operator_emails.split(",") if e.strip()}

    def assert_safe_for_environment(self) -> None:
        if self.veridex_env.lower() == "production":
            if self.veridex_model_mode == "demo_fixture":
                raise RuntimeError(
                    "VERIDEX_MODEL_MODE=demo_fixture is forbidden when VERIDEX_ENV=production."
                )
            if self.veridex_jwt_secret.startswith("dev-only-insecure"):
                raise RuntimeError("Set a strong random VERIDEX_JWT_SECRET in production.")
            if self.stripe_test_link_starter and "buy.stripe.com" in self.stripe_test_link_starter and "test_" not in self.stripe_test_link_starter:
                raise RuntimeError("Live Stripe checkout links are forbidden; use sandbox/test mode only.")
            if self.stripe_test_link_team and "buy.stripe.com" in self.stripe_test_link_team and "test_" not in self.stripe_test_link_team:
                raise RuntimeError("Live Stripe checkout links are forbidden; use sandbox/test mode only.")

    def db_engine_kind(self) -> str:
        return "postgres" if self.database_url.startswith("postgres") else "sqlite"

    def default_thresholds(self) -> dict[str, float | int]:
        return {
            "accuracy": self.veridex_threshold_accuracy,
            "faithfulness": self.veridex_threshold_faithfulness,
            "consistency": self.veridex_threshold_consistency,
            "disparity_pp": self.veridex_threshold_disparity_pp,
            "min_segment_rows": self.veridex_min_segment_rows,
            "contradiction_pair_cap": self.veridex_contradiction_pair_cap,
            "contradiction_seed": self.veridex_contradiction_seed,
        }


def validate_inference_url_allowed(url: str) -> None:
    """Reject any non-loopback inference URL at runtime."""
    if not _is_loopback_url(url):
        raise ValueError(
            "External inference URLs are blocked. Veridex permits loopback local inference only."
        )


def resolve_web_dist(settings: Settings) -> str | None:
    candidates = [
        settings.veridex_web_dist,
        os.path.join(os.getcwd(), "web", "dist"),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "web", "dist")),
    ]
    for path in candidates:
        if path and os.path.isdir(path) and os.path.isfile(os.path.join(path, "index.html")):
            return path
    return None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.assert_safe_for_environment()
    return settings


def reset_settings_cache() -> None:
    get_settings.cache_clear()
