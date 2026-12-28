"""Standalone background evaluation worker sharing the API package and database.

Run with:
    PYTHONPATH=api/src python -m veridex_api.worker
"""

from __future__ import annotations

import logging
import signal
import sys
import time
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from veridex_api.config import Settings, get_settings
from veridex_api.db import (
    CaseRow,
    CheckResult,
    CostEvent,
    Finding,
    Job,
    PolicyRuleRow,
    Run,
    get_engine_and_sessionmaker,
    init_db,
    utcnow,
)
from veridex_api.evaluator.pipeline import run_evaluation_graph
from veridex_api.evaluator.providers import get_provider
from veridex_api.queue import (
    claim_next_job,
    purge_expired_runs,
    record_worker_heartbeat,
    update_job_progress,
)
from veridex_api.storage import StorageClient

# Redacted structured logger — never logs raw prompts, responses, or PII.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [veridex-worker] %(message)s",
)
logger = logging.getLogger("veridex.worker")


def _persist_results_and_findings(
    db: Session,
    run: Run,
    final_state: dict[str, Any],
    manifest: dict[str, Any],
    fingerprint: str,
) -> tuple[str, int]:
    """Replace results & findings atomically to prevent duplicate rows on retry."""
    db.execute(delete(CheckResult).where(CheckResult.run_id == run.id))
    db.execute(delete(Finding).where(Finding.run_id == run.id))
    db.execute(delete(CostEvent).where(CostEvent.run_id == run.id))

    seen_keys: set[tuple[str, str]] = set()
    error_count = 0
    for r in final_state["results"]:
        key = (str(r["check_name"]), str(r["unit_key"]))
        if key in seen_keys:
            continue
        seen_keys.add(key)
        if r.get("status") == "error":
            error_count += 1
        db.add(
            CheckResult(
                run_id=run.id,
                owner_id=run.owner_id,
                check_name=r["check_name"],
                check_version=r["check_version"],
                unit=r["unit"],
                unit_key=r["unit_key"],
                case_ids_json=r["case_ids"],
                repeat_group=r.get("repeat_group"),
                segment=r.get("segment"),
                rule_id=r.get("rule_id"),
                status=r["status"],
                score=r.get("score"),
                threshold=r.get("threshold"),
                reason=r.get("reason", ""),
                evidence_json=r.get("evidence", {}),
            )
        )

    for f in final_state["report_summary"].get("findings", []):
        db.add(
            Finding(
                run_id=run.id,
                owner_id=run.owner_id,
                finding_key=f["finding_key"],
                check_name=f["check_name"],
                rule_or_issue=f["rule_or_issue"],
                title=f["title"],
                severity=f["severity"],
                severity_weight=f["severity_weight"],
                unit=f["unit"],
                affected_count=f["affected_count"],
                priority_score=f["priority_score"],
                affected_case_ids_json=f["affected_case_ids"],
                summary=f["summary"],
                recommended_fix=f["recommended_fix"],
            )
        )

    for c in final_state["cost_records"]:
        db.add(
            CostEvent(
                run_id=run.id,
                owner_id=run.owner_id,
                check_name=c.check_name,
                operation=c.operation,
                provider=c.provider,
                model_id=c.model_id,
                is_local=c.is_local,
                is_demo=c.is_demo,
                input_tokens=c.input_tokens,
                output_tokens=c.output_tokens,
                latency_ms=c.latency_ms,
                memory_mb=c.memory_mb,
                compute_seconds=c.compute_seconds,
                external_fee_usd=0.0,
                retry_number=c.retry_number,
                status=c.status,
            )
        )

    run.manifest_json = manifest
    run.config_fingerprint = fingerprint
    run.report_summary_json = final_state["report_summary"]
    run.completed_at = utcnow()
    final_status = "partial" if error_count > 0 else "complete"
    run.status = final_status
    return final_status, error_count


def execute_claimed_job(db: Session, job: Job, settings: Settings) -> str:
    """Execute one claimed job and return terminal status."""
    run = db.get(Run, job.run_id)
    if run is None or run.deleted_at is not None or run.status == "cancelled":
        job.status = "cancelled"
        job.stage = "cancelled"
        job.lease_owner = None
        job.lease_expires_at = None
        db.commit()
        return "cancelled"

    started = time.monotonic()
    cases_rows = db.execute(
        select(CaseRow).where(CaseRow.run_id == run.id).order_by(CaseRow.row_index.asc())
    ).scalars().all()
    rule_rows = db.execute(
        select(PolicyRuleRow).where(PolicyRuleRow.run_id == run.id).order_by(PolicyRuleRow.rule_id.asc())
    ).scalars().all()

    cases = [
        {
            "case_id": r.case_id,
            "prompt": r.prompt,
            "response": r.response,
            "expected_answer": r.expected_answer,
            "context": r.context,
            "repeat_group": r.repeat_group,
            "segment": r.segment,
            "outcome": r.outcome,
        }
        for r in cases_rows
    ]
    rules = [
        {
            "rule_id": pr.rule_id,
            "type": pr.rule_type,
            "rule": pr.rule_text,
            "mode": pr.rule_mode,
            "scope": pr.scope,
        }
        for pr in rule_rows
    ]

    thresholds = dict(run.settings_json.get("thresholds") or settings.default_thresholds())
    total_units = max(1, len(cases) * 5)
    update_job_progress(
        db, job.id, "accuracy", 0, total_units, checkpoint={"started": True}, lease_seconds=settings.veridex_worker_lease_seconds
    )

    def _progress(stage: str, done: int, total: int) -> None:
        if time.monotonic() - started > settings.veridex_max_run_duration_seconds:
            raise TimeoutError(
                f"Run exceeded max duration of {settings.veridex_max_run_duration_seconds}s."
            )
        alive = update_job_progress(
            db,
            job.id,
            stage,
            done,
            max(total, total_units),
            checkpoint={"last_stage": stage},
            lease_seconds=settings.veridex_worker_lease_seconds,
        )
        if not alive:
            raise InterruptedError("Job was cancelled or deleted during execution.")

    try:
        provider = get_provider(settings)
        final_state, manifest, fingerprint = run_evaluation_graph(
            run_id=run.id,
            title=run.title,
            cases=cases,
            rules=rules,
            thresholds=thresholds,
            provider=provider,
            input_sha256=run.input_sha256,
            policy_sha256=run.policy_sha256,
            monthly_volume=run.monthly_volume,
            cost_per_error_usd=run.cost_per_error_usd,
            progress_cb=_progress,
        )

        # Re-check cancellation/deletion before writing results (prevent resurrection)
        db.refresh(run)
        if run.deleted_at is not None or run.status == "cancelled":
            job.status = "cancelled"
            job.stage = "cancelled"
            job.lease_owner = None
            job.lease_expires_at = None
            db.commit()
            return "cancelled"

        final_status, err_count = _persist_results_and_findings(
            db, run, final_state, manifest, fingerprint
        )
        job.status = final_status
        job.stage = final_status
        job.completed_units = total_units
        job.total_units = total_units
        job.lease_owner = None
        job.lease_expires_at = None
        job.heartbeat_at = utcnow()
        job.last_error = f"{err_count} check item(s) returned errors." if err_count else None
        db.commit()
        logger.info("job_finished job_id=%s run_id=%s status=%s rows=%d errors=%d", job.id, run.id, final_status, len(cases), err_count)
        return final_status

    except InterruptedError:
        db.rollback()
        logger.info("job_cancelled job_id=%s run_id=%s", job.id, run.id)
        return "cancelled"
    except Exception as exc:
        db.rollback()
        job = db.get(Job, job.id)
        run = db.get(Run, run.id)
        err_text = f"{type(exc).__name__}: {str(exc)[:300]}"
        if job is not None:
            if job.attempt_count < job.max_attempts:
                job.status = "queued"
                job.stage = "retrying"
                job.lease_owner = None
                job.lease_expires_at = None
                job.last_error = err_text
                if run is not None:
                    run.status = "queued"
                    run.error_message = err_text
                db.commit()
                logger.warning("job_retry_scheduled job_id=%s attempt=%d err=%s", job.id, job.attempt_count, err_text)
                return "queued"
            job.status = "failed"
            job.stage = "failed"
            job.lease_owner = None
            job.lease_expires_at = None
            job.last_error = err_text
        if run is not None:
            run.status = "failed"
            run.error_message = err_text
            run.completed_at = utcnow()
        db.commit()
        logger.error("job_failed job_id=%s run_id=%s err=%s", job.id if job else "?", run.id if run else "?", err_text)
        return "failed"


def run_worker_once(settings: Settings | None = None) -> str | None:
    """Claim and process a single queued job (used in tests and worker loop)."""
    cfg = settings or get_settings()
    _, factory = get_engine_and_sessionmaker(cfg.database_url)
    with factory() as db:
        record_worker_heartbeat(db, cfg.veridex_worker_id, "polling")
        job = claim_next_job(db, cfg.veridex_worker_id, cfg.veridex_worker_lease_seconds)
        if job is None:
            return None
        record_worker_heartbeat(db, cfg.veridex_worker_id, "running", current_job_id=job.id)
        status = execute_claimed_job(db, job, cfg)
        record_worker_heartbeat(db, cfg.veridex_worker_id, "idle")
        return status


def main() -> int:
    settings = get_settings()
    init_db(settings.database_url)
    storage = StorageClient(settings)
    _, factory = get_engine_and_sessionmaker(settings.database_url)

    stop = False

    def _handle_stop(_signum: int, _frame: Any) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    logger.info(
        "worker_started id=%s db=%s model_mode=%s",
        settings.veridex_worker_id,
        settings.db_engine_kind(),
        settings.veridex_model_mode,
    )
    last_purge = 0.0
    while not stop:
        try:
            if time.monotonic() - last_purge > 3600:
                with factory() as db:
                    purged = purge_expired_runs(db, storage)
                    if purged:
                        logger.info("retention_purge_completed runs_purged=%d", purged)
                last_purge = time.monotonic()

            status = run_worker_once(settings)
            if status is None:
                time.sleep(settings.veridex_worker_poll_seconds)
        except Exception as exc:
            logger.error("worker_loop_error err=%s", f"{type(exc).__name__}: {exc}")
            time.sleep(2.0)

    logger.info("worker_stopped id=%s", settings.veridex_worker_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
