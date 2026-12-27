"""Scheduled Celery Beat tasks and async domain sweep implementations."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Coroutine
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit_event, verify_audit_chain
from app.core.config import get_settings
from app.core.database import create_engine_and_sessionmaker, init_db
from app.core.telemetry import PropertyOpsTelemetry
from app.inspections.models import InspectionChecklist
from app.leases.models import LeaseRecord, TenantNotice
from app.maintenance.models import MaintenanceTicket
from app.vendors.models import VendorQuote
from app.workers.celery_app import celery_app

MAINTENANCE_SLA_HOURS: dict[str, float] = {
    "emergency": 2.0,
    "urgent": 12.0,
}
DEFAULT_INSPECTION_SLA_HOURS = 48.0
DEFAULT_VENDOR_QUOTE_SLA_HOURS = 24.0


def _as_utc(dt: datetime) -> datetime:
    """Normalize naive SQLite datetimes to timezone-aware UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _run_async_coro[T](coro: Coroutine[Any, Any, T]) -> T:
    """Execute an async coroutine safely from sync Celery workers or eager async tests."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(asyncio.run, coro)
        return future.result()


async def _execute_with_session(
    database_url: str | None,
    runner: Callable[[AsyncSession], Awaitable[dict[str, Any]]],
) -> dict[str, Any]:
    """Open an isolated async SQLAlchemy session for standalone Celery task execution."""
    resolved_url = database_url or get_settings().database_url
    engine, session_factory = create_engine_and_sessionmaker(resolved_url)
    try:
        await init_db(engine)
        async with session_factory() as db:
            return await runner(db)
    finally:
        await engine.dispose()


async def run_maintenance_sla_sweep(
    db: AsyncSession,
    *,
    now: datetime | None = None,
    telemetry: PropertyOpsTelemetry | None = None,
) -> dict[str, Any]:
    """Sweep open emergency/urgent work orders and escalate those breaching SLA thresholds."""
    current = _as_utc(now) if now is not None else datetime.now(UTC)
    tickets = (
        (
            await db.execute(
                select(MaintenanceTicket).where(
                    MaintenanceTicket.urgency.in_(tuple(MAINTENANCE_SLA_HOURS.keys())),
                    MaintenanceTicket.status.notin_(("resolved", "escalated")),
                )
            )
        )
        .scalars()
        .all()
    )

    escalated_ids: list[str] = []
    for ticket in tickets:
        threshold_hours = MAINTENANCE_SLA_HOURS[ticket.urgency]
        elapsed_hours = (current - _as_utc(ticket.created_at)).total_seconds() / 3600.0
        if elapsed_hours >= threshold_hours:
            ticket.status = "escalated"
            escalated_ids.append(ticket.id)
            await record_audit_event(
                db,
                actor="celery-beat-worker",
                action="sla_breach_escalated",
                entity_type="maintenance_ticket",
                entity_id=ticket.id,
                summary=(
                    f"Escalated {ticket.urgency} work order on {ticket.unit_label} after "
                    f"{elapsed_hours:.1f}h (SLA {threshold_hours:.0f}h)"
                ),
                metadata={
                    "urgency": ticket.urgency,
                    "elapsed_hours": round(elapsed_hours, 2),
                    "sla_threshold_hours": threshold_hours,
                },
            )

    await record_audit_event(
        db,
        actor="celery-beat-worker",
        action="worker_maintenance_sla_sweep",
        entity_type="worker_sweep",
        entity_id="maintenance_sla_sweep",
        summary=(
            f"Checked {len(tickets)} emergency/urgent tickets; escalated {len(escalated_ids)}."
        ),
        metadata={
            "checked_tickets": len(tickets),
            "breached_count": len(escalated_ids),
            "escalated_ticket_ids": escalated_ids,
        },
    )
    await db.commit()

    if telemetry is not None:
        await telemetry.refresh_live_gauges(db)

    return {
        "task_key": "maintenance_sla_sweep",
        "status": "ok",
        "checked_tickets": len(tickets),
        "breached_count": len(escalated_ids),
        "escalated_ticket_ids": escalated_ids,
        "sla_thresholds_hours": dict(MAINTENANCE_SLA_HOURS),
        "flagged_items": len(escalated_ids),
        "ran_at": current.isoformat(),
    }


async def run_lease_renewal_window_check(
    db: AsyncSession,
    *,
    now: datetime | None = None,
    telemetry: PropertyOpsTelemetry | None = None,
) -> dict[str, Any]:
    """Bucket expiring leases into 30/60/90-day windows and queue HITL renewal drafts."""
    current = _as_utc(now) if now is not None else datetime.now(UTC)
    leases = (
        (
            await db.execute(
                select(LeaseRecord)
                .where(LeaseRecord.days_to_expiry <= 90)
                .order_by(LeaseRecord.days_to_expiry.asc())
            )
        )
        .scalars()
        .all()
    )

    existing_notices = (await db.execute(select(TenantNotice))).scalars().all()
    units_with_renewal_notice = {
        n.unit_label
        for n in existing_notices
        if n.notice_type in ("30_day_renewal_final", "60_day_renewal_offer")
    }

    bucket_30: list[str] = []
    bucket_60: list[str] = []
    bucket_90: list[str] = []
    drafted_notice_ids: list[str] = []

    for lease in leases:
        if lease.days_to_expiry <= 30:
            bucket_30.append(lease.id)
        elif lease.days_to_expiry <= 60:
            bucket_60.append(lease.id)
        else:
            bucket_90.append(lease.id)

        if lease.days_to_expiry <= 60 and lease.unit_label not in units_with_renewal_notice:
            notice_type = (
                "30_day_renewal_final" if lease.days_to_expiry <= 30 else "60_day_renewal_offer"
            )
            proposed_rent = round(lease.monthly_rent * 1.03, 2)
            notice = TenantNotice(
                unit_label=lease.unit_label,
                resident_name=lease.resident_name,
                notice_type=notice_type,
                subject=(
                    f"Lease Renewal Window Notice ({lease.days_to_expiry}d) — {lease.unit_label}"
                ),
                body_preview=(
                    f"12-month renewal proposal (${proposed_rent:.2f}/mo) queued by scheduled "
                    "sweep for mandatory HITL property-manager approval."
                ),
                status="pending_approval",
            )
            db.add(notice)
            await db.flush()
            drafted_notice_ids.append(notice.id)
            units_with_renewal_notice.add(lease.unit_label)

    await record_audit_event(
        db,
        actor="celery-beat-worker",
        action="worker_lease_renewal_window_check",
        entity_type="worker_sweep",
        entity_id="lease_renewal_window_check",
        summary=(
            f"Evaluated {len(leases)} leases (30d={len(bucket_30)}, 60d={len(bucket_60)}, "
            f"90d={len(bucket_90)}); drafted {len(drafted_notice_ids)} HITL renewal notices."
        ),
        metadata={
            "checked_leases": len(leases),
            "buckets": {
                "30d": len(bucket_30),
                "60d": len(bucket_60),
                "90d": len(bucket_90),
            },
            "drafted_notice_ids": drafted_notice_ids,
        },
    )
    await db.commit()

    if telemetry is not None:
        await telemetry.refresh_live_gauges(db)

    return {
        "task_key": "lease_renewal_window_check",
        "status": "ok",
        "checked_leases": len(leases),
        "buckets": {
            "30d": len(bucket_30),
            "60d": len(bucket_60),
            "90d": len(bucket_90),
        },
        "notices_drafted": len(drafted_notice_ids),
        "drafted_notice_ids": drafted_notice_ids,
        "flagged_items": len(drafted_notice_ids),
        "ran_at": current.isoformat(),
    }


async def run_turnover_and_quote_sla_sweep(
    db: AsyncSession,
    *,
    now: datetime | None = None,
    inspection_sla_hours: float = DEFAULT_INSPECTION_SLA_HOURS,
    quote_sla_hours: float = DEFAULT_VENDOR_QUOTE_SLA_HOURS,
    telemetry: PropertyOpsTelemetry | None = None,
) -> dict[str, Any]:
    """Flag overdue pending turnover inspections and stale un-awarded vendor quotes."""
    current = _as_utc(now) if now is not None else datetime.now(UTC)

    pending_inspections = (
        (
            await db.execute(
                select(InspectionChecklist).where(InspectionChecklist.status != "completed")
            )
        )
        .scalars()
        .all()
    )
    overdue_inspection_ids: list[str] = []
    for insp in pending_inspections:
        elapsed_hours = (current - _as_utc(insp.created_at)).total_seconds() / 3600.0
        if elapsed_hours >= inspection_sla_hours:
            insp.status = "sla_overdue"
            overdue_inspection_ids.append(insp.id)

    pending_quotes = (
        (await db.execute(select(VendorQuote).where(VendorQuote.status == "submitted")))
        .scalars()
        .all()
    )
    stale_quote_ids: list[str] = []
    for quote in pending_quotes:
        elapsed_hours = (current - _as_utc(quote.created_at)).total_seconds() / 3600.0
        if elapsed_hours >= quote_sla_hours:
            quote.status = "sla_review"
            stale_quote_ids.append(quote.id)

    flagged = len(overdue_inspection_ids) + len(stale_quote_ids)
    await record_audit_event(
        db,
        actor="celery-beat-worker",
        action="worker_turnover_quote_sla_sweep",
        entity_type="worker_sweep",
        entity_id="turnover_and_quote_sla_sweep",
        summary=(
            f"Checked {len(pending_inspections)} pending inspections "
            f"({len(overdue_inspection_ids)} overdue) and {len(pending_quotes)} pending quotes "
            f"({len(stale_quote_ids)} stale)."
        ),
        metadata={
            "overdue_inspection_ids": overdue_inspection_ids,
            "stale_quote_ids": stale_quote_ids,
            "inspection_sla_hours": inspection_sla_hours,
            "quote_sla_hours": quote_sla_hours,
        },
    )
    await db.commit()

    if telemetry is not None:
        await telemetry.refresh_live_gauges(db)

    return {
        "task_key": "turnover_and_quote_sla_sweep",
        "status": "ok",
        "pending_inspections_checked": len(pending_inspections),
        "overdue_inspection_ids": overdue_inspection_ids,
        "pending_quotes_checked": len(pending_quotes),
        "stale_quote_ids": stale_quote_ids,
        "sla_thresholds_hours": {
            "inspection": inspection_sla_hours,
            "vendor_quote": quote_sla_hours,
        },
        "flagged_items": flagged,
        "ran_at": current.isoformat(),
    }


async def run_audit_chain_integrity_verify(
    db: AsyncSession,
    *,
    now: datetime | None = None,
    telemetry: PropertyOpsTelemetry | None = None,
) -> dict[str, Any]:
    """Verify full SHA-256 hash-chain integrity across all audit_logs records."""
    current = _as_utc(now) if now is not None else datetime.now(UTC)
    verification = await verify_audit_chain(db)
    valid = bool(verification["valid"])
    total_entries = int(verification["total_entries"])
    broken_at = verification["broken_at_sequence"]
    latest_hash = verification["latest_hash"]

    if valid:
        entry = await record_audit_event(
            db,
            actor="celery-beat-worker",
            action="worker_audit_chain_verified",
            entity_type="audit_chain",
            entity_id="audit_logs",
            summary=f"Verified intact SHA-256 audit chain across {total_entries} entries.",
            metadata={"verified_entries": total_entries, "latest_hash": latest_hash},
        )
        await db.commit()
        total_entries = entry.sequence_num
        latest_hash = entry.entry_hash

    if telemetry is not None:
        telemetry.update_audit_chain_status(valid=valid, total_entries=total_entries)

    return {
        "task_key": "audit_chain_integrity_verify",
        "status": "ok" if valid else "tamper_detected",
        "valid": valid,
        "total_entries": total_entries,
        "latest_hash": latest_hash,
        "broken_at_sequence": broken_at,
        "flagged_items": 0 if valid else 1,
        "ran_at": current.isoformat(),
    }


@celery_app.task(name="app.workers.tasks.maintenance_sla_sweep")
def maintenance_sla_sweep_task(database_url: str | None = None) -> dict[str, Any]:
    """Celery task wrapper for emergency/urgent maintenance SLA breach escalation sweep."""
    return _run_async_coro(_execute_with_session(database_url, run_maintenance_sla_sweep))


@celery_app.task(name="app.workers.tasks.lease_renewal_window_check")
def lease_renewal_window_check_task(database_url: str | None = None) -> dict[str, Any]:
    """Celery task wrapper for upcoming 30/60/90-day lease renewal & notice window check."""
    return _run_async_coro(_execute_with_session(database_url, run_lease_renewal_window_check))


@celery_app.task(name="app.workers.tasks.turnover_and_quote_sla_sweep")
def turnover_and_quote_sla_sweep_task(database_url: str | None = None) -> dict[str, Any]:
    """Celery task wrapper for pending turnover inspection & vendor quote SLA sweep."""
    return _run_async_coro(_execute_with_session(database_url, run_turnover_and_quote_sla_sweep))


@celery_app.task(name="app.workers.tasks.audit_chain_integrity_verify")
def audit_chain_integrity_verify_task(database_url: str | None = None) -> dict[str, Any]:
    """Celery task wrapper for SHA-256 audit-chain integrity verification."""
    return _run_async_coro(_execute_with_session(database_url, run_audit_chain_integrity_verify))


AsyncSweepFn = Callable[..., Awaitable[dict[str, Any]]]

ASYNC_TASK_RUNNERS: dict[str, AsyncSweepFn] = {
    "maintenance_sla_sweep": run_maintenance_sla_sweep,
    "lease_renewal_window_check": run_lease_renewal_window_check,
    "turnover_and_quote_sla_sweep": run_turnover_and_quote_sla_sweep,
    "audit_chain_integrity_verify": run_audit_chain_integrity_verify,
}

CELERY_TASK_HANDLES: dict[str, Any] = {
    "maintenance_sla_sweep": maintenance_sla_sweep_task,
    "lease_renewal_window_check": lease_renewal_window_check_task,
    "turnover_and_quote_sla_sweep": turnover_and_quote_sla_sweep_task,
    "audit_chain_integrity_verify": audit_chain_integrity_verify_task,
}
