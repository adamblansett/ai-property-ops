"""Celery application and Beat periodic schedule definitions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from celery import Celery
from celery.schedules import crontab

from app.core.config import Settings, get_settings


@dataclass(frozen=True)
class ScheduledTaskSpec:
    """Declarative metadata describing a periodic Celery Beat operational sweep."""

    task_key: str
    celery_task_name: str
    cron: str
    schedule_description: str
    description: str
    crontab_kwargs: dict[str, Any]


SCHEDULE_SPECS: tuple[ScheduledTaskSpec, ...] = (
    ScheduledTaskSpec(
        task_key="maintenance_sla_sweep",
        celery_task_name="app.workers.tasks.maintenance_sla_sweep",
        cron="*/15 * * * *",
        schedule_description="Every 15 minutes",
        description=(
            "Escalate open emergency (2h SLA) and urgent (12h SLA) maintenance work orders "
            "that exceed response thresholds."
        ),
        crontab_kwargs={"minute": "*/15"},
    ),
    ScheduledTaskSpec(
        task_key="lease_renewal_window_check",
        celery_task_name="app.workers.tasks.lease_renewal_window_check",
        cron="0 8 * * *",
        schedule_description="Daily at 08:00 UTC",
        description=(
            "Evaluate 30/60/90-day lease renewal windows and queue HITL-gated renewal "
            "notice drafts for property-manager sign-off."
        ),
        crontab_kwargs={"minute": 0, "hour": 8},
    ),
    ScheduledTaskSpec(
        task_key="turnover_and_quote_sla_sweep",
        celery_task_name="app.workers.tasks.turnover_and_quote_sla_sweep",
        cron="0 */4 * * *",
        schedule_description="Every 4 hours",
        description=(
            "Sweep pending move-in/move-out turnover inspections and un-awarded vendor "
            "quotes exceeding SLA turnaround windows."
        ),
        crontab_kwargs={"minute": 0, "hour": "*/4"},
    ),
    ScheduledTaskSpec(
        task_key="audit_chain_integrity_verify",
        celery_task_name="app.workers.tasks.audit_chain_integrity_verify",
        cron="5 * * * *",
        schedule_description="Hourly at :05 UTC",
        description=(
            "Verify end-to-end SHA-256 hash-chain integrity across all persisted "
            "property operations audit log records."
        ),
        crontab_kwargs={"minute": 5},
    ),
)


def build_beat_schedule() -> dict[str, dict[str, Any]]:
    """Construct the Celery Beat schedule dictionary from declarative specs."""
    return {
        spec.task_key: {
            "task": spec.celery_task_name,
            "schedule": crontab(**spec.crontab_kwargs),
        }
        for spec in SCHEDULE_SPECS
    }


def create_celery_app(settings: Settings | None = None) -> Celery:
    """Create and configure the Celery instance with Beat schedules."""
    cfg = settings or get_settings()
    instance = Celery(
        "ai_property_ops",
        broker=cfg.celery_broker_url,
        backend=cfg.celery_result_backend,
        include=["app.workers.tasks"],
    )
    instance.conf.update(
        task_always_eager=cfg.celery_task_always_eager,
        task_eager_propagates=True,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        beat_schedule=build_beat_schedule(),
    )
    return instance


celery_app = create_celery_app()
