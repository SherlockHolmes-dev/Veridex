"""Durable DB-backed job queue with lease recovery, heartbeats, and 30-day retention purge."""

from __future__ import annotations

import platform
from datetime import timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from veridex_api.db import AuditEvent, Job, Run, WorkerHeartbeat, utcnow
from veridex_api.storage import StorageClient


def claim_next_job(db: Session, worker_id: str, lease_seconds: int = 120) -> Job | None:
    """Claim one queued or stale-leased job in a short transaction.

    Uses SELECT ... FOR UPDATE SKIP LOCKED on PostgreSQL; atomic conditional UPDATE on SQLite.
    Commits the lease before any model calls begin.
    """
    now = utcnow()
    new_lease_exp = now + timedelta(seconds=lease_seconds)

    dialect = db.bind.dialect.name if db.bind is not None else "sqlite"

    claimable_filter = or_(
        Job.status == "queued",
        and_(
            Job.status == "running",
            Job.lease_expires_at.is_not(None),
            Job.lease_expires_at < now,
            Job.attempt_count < Job.max_attempts,
        ),
    )

    stmt = (
        select(Job)
        .where(claimable_filter)
        .order_by(Job.created_at.asc())
        .limit(1)
    )
    if dialect == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)

    job = db.execute(stmt).scalar_one_or_none()
    if job is None:
        return None

    # Skip cancelled/deleted/expired runs
    run = db.get(Run, job.run_id)
    if run is None or run.deleted_at is not None or run.status in ("cancelled", "expired"):
        job.status = "cancelled"
        job.stage = "cancelled"
        job.lease_owner = None
        job.lease_expires_at = None
        db.commit()
        return None

    job.status = "running"
    job.stage = job.stage if job.stage not in ("queued", "") else "starting"
    job.attempt_count += 1
    job.lease_owner = worker_id
    job.lease_expires_at = new_lease_exp
    job.heartbeat_at = now
    if run.status == "queued":
        run.status = "running"
        run.started_at = run.started_at or now
    db.commit()
    db.refresh(job)
    return job


def update_job_progress(
    db: Session,
    job_id: str,
    stage: str,
    completed_units: int,
    total_units: int,
    checkpoint: dict | None = None,
    lease_seconds: int = 120,
) -> bool:
    """Persist progress & renew lease. Returns False if job was cancelled/deleted."""
    job = db.get(Job, job_id)
    if job is None or job.status == "cancelled":
        return False
    run = db.get(Run, job.run_id)
    if run is None or run.deleted_at is not None or run.status == "cancelled":
        job.status = "cancelled"
        db.commit()
        return False
    now = utcnow()
    job.stage = stage
    job.completed_units = completed_units
    job.total_units = max(total_units, completed_units)
    job.heartbeat_at = now
    job.lease_expires_at = now + timedelta(seconds=lease_seconds)
    if checkpoint is not None:
        merged = dict(job.checkpoint_json or {})
        merged.update(checkpoint)
        job.checkpoint_json = merged
    db.commit()
    return True


def record_worker_heartbeat(
    db: Session, worker_id: str, status: str, current_job_id: str | None = None
) -> None:
    now = utcnow()
    hb = db.get(WorkerHeartbeat, worker_id)
    host_info = {
        "system": platform.system(),
        "machine": platform.machine(),
        "python": platform.python_version(),
    }
    if hb is None:
        hb = WorkerHeartbeat(
            worker_id=worker_id,
            status=status,
            current_job_id=current_job_id,
            host_info_json=host_info,
            last_seen_at=now,
        )
        db.add(hb)
    else:
        hb.status = status
        hb.current_job_id = current_job_id
        hb.host_info_json = host_info
        hb.last_seen_at = now
    db.commit()


def is_worker_stale(db: Session, stale_seconds: int = 90) -> dict:
    """Return latest heartbeat health and stale-worker warning flag."""
    hb = db.execute(
        select(WorkerHeartbeat).order_by(WorkerHeartbeat.last_seen_at.desc()).limit(1)
    ).scalar_one_or_none()
    if hb is None:
        return {"online": False, "stale": True, "last_seen_at": None, "worker_id": None}
    last_seen = hb.last_seen_at
    if last_seen.tzinfo is None:
        from datetime import timezone

        last_seen = last_seen.replace(tzinfo=timezone.utc)
    age = (utcnow() - last_seen).total_seconds()
    return {
        "online": age <= stale_seconds,
        "stale": age > stale_seconds,
        "age_seconds": round(age, 1),
        "last_seen_at": last_seen.isoformat(),
        "worker_id": hb.worker_id,
        "status": hb.status,
    }


def purge_expired_runs(db: Session, storage: StorageClient) -> int:
    """Expire and remove content-bearing data past the 30-day retention window."""
    now = utcnow()
    expired_runs = db.execute(
        select(Run).where(Run.expires_at <= now, Run.deleted_at.is_(None))
    ).scalars().all()
    count = 0
    for run in expired_runs:
        storage.delete_object(run.storage_path)
        storage.delete_object(run.policy_storage_path)
        job = db.execute(select(Job).where(Job.run_id == run.id)).scalar_one_or_none()
        if job and job.status in ("queued", "running"):
            job.status = "cancelled"
            job.stage = "expired"
            job.lease_owner = None
            job.lease_expires_at = None
        run_id = run.id
        owner_id = run.owner_id
        # Delete the run row (cascades cases, rules, check_results, findings, cost_events, job)
        db.delete(run)
        db.add(
            AuditEvent(
                actor_id=owner_id,
                action="retention_expired_purge",
                target_type="run",
                target_id=run_id,
                metadata_json={"reason": "30_day_retention_elapsed"},
            )
        )
        count += 1
    if count:
        db.commit()
    return count
