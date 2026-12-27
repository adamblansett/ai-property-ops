"""Prometheus telemetry registry, live operational gauges, and HTTP metrics middleware."""

from __future__ import annotations

import re
import time

from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.audit import verify_audit_chain
from app.inspections.models import InspectionChecklist
from app.leases.models import LeaseRecord, TenantNotice
from app.maintenance.models import MaintenanceTicket
from app.vendors.models import VendorQuote

PROMETHEUS_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"

_UUID_SEGMENT_RE = re.compile(
    r"/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}(?=/|$)"
)


def _normalize_path(scope: Scope) -> str:
    """Resolve a bounded-cardinality path label using the matched FastAPI route when available."""
    route = scope.get("route")
    route_path = getattr(route, "path", None)
    if isinstance(route_path, str) and route_path:
        return route_path
    raw_path = str(scope.get("path", "/"))
    return _UUID_SEGMENT_RE.sub("/{id}", raw_path)


class PropertyOpsTelemetry:
    """Per-application Prometheus metrics registry for AI Property Operations Coordinator."""

    def __init__(self, registry: CollectorRegistry | None = None) -> None:
        self.registry = registry or CollectorRegistry()

        self.http_requests_total = Counter(
            "property_ops_http_requests_total",
            "Total HTTP requests served by AI Property Operations Coordinator.",
            ["method", "path", "status_code"],
            registry=self.registry,
        )
        self.http_request_duration_seconds = Histogram(
            "property_ops_http_request_duration_seconds",
            "HTTP request latency in seconds.",
            ["method", "path"],
            buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
            registry=self.registry,
        )

        self.open_work_orders = Gauge(
            "property_ops_open_work_orders",
            "Count of active (non-resolved) maintenance work orders.",
            registry=self.registry,
        )
        self.emergency_work_orders = Gauge(
            "property_ops_emergency_work_orders",
            "Count of active emergency maintenance work orders.",
            registry=self.registry,
        )
        self.urgent_work_orders = Gauge(
            "property_ops_urgent_work_orders",
            "Count of active urgent maintenance work orders.",
            registry=self.registry,
        )
        self.escalated_work_orders = Gauge(
            "property_ops_escalated_work_orders",
            "Count of SLA-escalated maintenance work orders.",
            registry=self.registry,
        )

        self.lease_renewals_window = Gauge(
            "property_ops_lease_renewals_window",
            "Leases expiring within upcoming renewal notice windows (30d, 60d, 90d).",
            ["window"],
            registry=self.registry,
        )
        self.pending_hitl_notices = Gauge(
            "property_ops_pending_hitl_notices",
            "Formal tenant notices awaiting HITL property-manager approval.",
            registry=self.registry,
        )
        self.pending_vendor_quotes = Gauge(
            "property_ops_pending_vendor_quotes",
            "Vendor quotes awaiting award or review.",
            registry=self.registry,
        )
        self.pending_inspections = Gauge(
            "property_ops_pending_inspections",
            "Turnover inspections pending completion.",
            registry=self.registry,
        )

        self.hitl_notice_approvals_total = Counter(
            "property_ops_hitl_notice_approvals_total",
            "Total HITL lease/resident notice approval and dispatch gate outcomes.",
            ["action", "notice_type"],
            registry=self.registry,
        )

        self.worker_runs_total = Counter(
            "property_ops_worker_runs_total",
            "Total scheduled or manual Celery worker task executions.",
            ["task_key", "status"],
            registry=self.registry,
        )
        self.worker_last_run_duration_seconds = Gauge(
            "property_ops_worker_last_run_duration_seconds",
            "Duration in seconds of the most recent run for each worker task.",
            ["task_key"],
            registry=self.registry,
        )
        self.worker_items_flagged_total = Counter(
            "property_ops_worker_items_flagged_total",
            "Total operational items escalated or flagged by scheduled sweeps.",
            ["task_key"],
            registry=self.registry,
        )

        self.audit_chain_valid = Gauge(
            "property_ops_audit_chain_valid",
            "Live SHA-256 audit-chain integrity health (1 = valid, 0 = tamper detected).",
            registry=self.registry,
        )
        self.audit_chain_entries = Gauge(
            "property_ops_audit_chain_entries",
            "Total immutable entries currently persisted in the SHA-256 audit ledger.",
            registry=self.registry,
        )

        # Initialize standard lease renewal window labels so they always appear on scrape.
        for window in ("30d", "60d", "90d"):
            self.lease_renewals_window.labels(window=window).set(0)
        self.audit_chain_valid.set(1.0)
        self.audit_chain_entries.set(0)

    def record_http_request(
        self, *, method: str, path: str, status_code: int, duration_seconds: float
    ) -> None:
        self.http_requests_total.labels(
            method=method.upper(),
            path=path,
            status_code=str(status_code),
        ).inc()
        self.http_request_duration_seconds.labels(
            method=method.upper(),
            path=path,
        ).observe(max(duration_seconds, 0.0))

    def record_hitl_notice_action(self, *, action: str, notice_type: str) -> None:
        self.hitl_notice_approvals_total.labels(
            action=action,
            notice_type=notice_type,
        ).inc()

    def record_worker_run(
        self,
        *,
        task_key: str,
        status: str,
        duration_seconds: float,
        flagged_items: int = 0,
    ) -> None:
        self.worker_runs_total.labels(task_key=task_key, status=status).inc()
        self.worker_last_run_duration_seconds.labels(task_key=task_key).set(
            max(duration_seconds, 0.0)
        )
        if flagged_items > 0:
            self.worker_items_flagged_total.labels(task_key=task_key).inc(flagged_items)

    def update_audit_chain_status(self, *, valid: bool, total_entries: int) -> None:
        self.audit_chain_valid.set(1.0 if valid else 0.0)
        self.audit_chain_entries.set(float(total_entries))

    async def refresh_live_gauges(self, db: AsyncSession) -> None:
        """Refresh live domain gauges and SHA-256 audit-chain health from the database."""
        open_wo = (
            await db.execute(
                select(func.count())
                .select_from(MaintenanceTicket)
                .where(MaintenanceTicket.status != "resolved")
            )
        ).scalar_one()
        emergency_wo = (
            await db.execute(
                select(func.count())
                .select_from(MaintenanceTicket)
                .where(
                    MaintenanceTicket.urgency == "emergency",
                    MaintenanceTicket.status != "resolved",
                )
            )
        ).scalar_one()
        urgent_wo = (
            await db.execute(
                select(func.count())
                .select_from(MaintenanceTicket)
                .where(
                    MaintenanceTicket.urgency == "urgent",
                    MaintenanceTicket.status != "resolved",
                )
            )
        ).scalar_one()
        escalated_wo = (
            await db.execute(
                select(func.count())
                .select_from(MaintenanceTicket)
                .where(MaintenanceTicket.status == "escalated")
            )
        ).scalar_one()

        leases_30 = (
            await db.execute(
                select(func.count())
                .select_from(LeaseRecord)
                .where(LeaseRecord.days_to_expiry <= 30)
            )
        ).scalar_one()
        leases_60 = (
            await db.execute(
                select(func.count())
                .select_from(LeaseRecord)
                .where(LeaseRecord.days_to_expiry <= 60)
            )
        ).scalar_one()
        leases_90 = (
            await db.execute(
                select(func.count())
                .select_from(LeaseRecord)
                .where(LeaseRecord.days_to_expiry <= 90)
            )
        ).scalar_one()

        pending_notices = (
            await db.execute(
                select(func.count())
                .select_from(TenantNotice)
                .where(TenantNotice.status == "pending_approval")
            )
        ).scalar_one()
        pending_quotes = (
            await db.execute(
                select(func.count())
                .select_from(VendorQuote)
                .where(VendorQuote.status == "submitted")
            )
        ).scalar_one()
        pending_inspections = (
            await db.execute(
                select(func.count())
                .select_from(InspectionChecklist)
                .where(InspectionChecklist.status != "completed")
            )
        ).scalar_one()

        audit_verification = await verify_audit_chain(db)

        self.open_work_orders.set(float(open_wo))
        self.emergency_work_orders.set(float(emergency_wo))
        self.urgent_work_orders.set(float(urgent_wo))
        self.escalated_work_orders.set(float(escalated_wo))
        self.lease_renewals_window.labels(window="30d").set(float(leases_30))
        self.lease_renewals_window.labels(window="60d").set(float(leases_60))
        self.lease_renewals_window.labels(window="90d").set(float(leases_90))
        self.pending_hitl_notices.set(float(pending_notices))
        self.pending_vendor_quotes.set(float(pending_quotes))
        self.pending_inspections.set(float(pending_inspections))
        self.update_audit_chain_status(
            valid=bool(audit_verification["valid"]),
            total_entries=int(audit_verification["total_entries"]),
        )

    def render_prometheus(self) -> bytes:
        """Serialize all registered metrics in Prometheus text exposition 0.0.4 format."""
        return bytes(generate_latest(self.registry))


class TelemetryMiddleware:
    """Pure ASGI middleware recording HTTP request counts and duration histograms."""

    def __init__(self, app: ASGIApp, telemetry: PropertyOpsTelemetry) -> None:
        self.app = app
        self.telemetry = telemetry

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()
        status_code = 500
        method = str(scope.get("method", "GET"))

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration = time.perf_counter() - start
            path = _normalize_path(scope)
            self.telemetry.record_http_request(
                method=method,
                path=path,
                status_code=status_code,
                duration_seconds=duration,
            )
