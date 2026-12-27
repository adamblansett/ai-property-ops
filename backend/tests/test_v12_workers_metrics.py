"""Tests for v1.2.0 Celery Beat scheduled workers, RBAC API, eager mode, and Prometheus /metrics."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.config import Settings
from app.inspections.models import InspectionChecklist
from app.leases.models import LeaseRecord
from app.main import create_app
from app.maintenance.models import MaintenanceTicket
from app.vendors.models import VendorQuote
from app.workers.celery_app import SCHEDULE_SPECS, celery_app
from app.workers.tasks import (
    audit_chain_integrity_verify_task,
    lease_renewal_window_check_task,
    maintenance_sla_sweep_task,
    run_audit_chain_integrity_verify,
    run_lease_renewal_window_check,
    run_maintenance_sla_sweep,
    run_turnover_and_quote_sla_sweep,
    turnover_and_quote_sla_sweep_task,
)


@asynccontextmanager
async def _app_and_client(
    tmp_path: Path,
    *,
    db_name: str = "v12_test.db",
    task_execution_mode: str = "inline",
    celery_task_always_eager: bool = False,
    worker_admin_token: str = "",
    rate_limit_enabled: bool = True,
    rate_limit_requests_per_minute: int = 120,
) -> AsyncIterator[tuple[object, AsyncClient, str]]:
    db_file = tmp_path / db_name
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    cfg = Settings(
        app_env="test",
        database_url=db_url,
        auto_seed_demo_data=True,
        task_execution_mode=task_execution_mode,  # type: ignore[arg-type]
        celery_task_always_eager=celery_task_always_eager,
        worker_admin_token=worker_admin_token,
        rate_limit_enabled=rate_limit_enabled,
        rate_limit_requests_per_minute=rate_limit_requests_per_minute,
    )
    app = create_app(cfg)
    transport = ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        yield app, client, db_url


async def test_worker_schedules_catalog_and_beat_registration(tmp_path: Path) -> None:
    async with _app_and_client(tmp_path, db_name="schedules.db") as (_app, client, _db_url):
        resp = await client.get("/api/v1/workers/schedules")
        assert resp.status_code == 200
        schedules = resp.json()
        keys = {item["task_key"] for item in schedules}
        expected_keys = {
            "maintenance_sla_sweep",
            "lease_renewal_window_check",
            "turnover_and_quote_sla_sweep",
            "audit_chain_integrity_verify",
        }
        assert keys == expected_keys
        assert set(celery_app.conf.beat_schedule.keys()) == expected_keys
        assert len(SCHEDULE_SPECS) == 4


async def test_all_four_scheduled_sweep_tasks_domain_logic(tmp_path: Path) -> None:
    async with _app_and_client(tmp_path, db_name="sweeps.db") as (app, _client, _db_url):
        session_factory = app.state.session_factory  # type: ignore[attr-defined]
        now = datetime.now(UTC)

        async with session_factory() as db:
            # 1. Seed SLA-breaching emergency (3h old) & urgent (15h old) tickets
            old_emg = MaintenanceTicket(
                unit_label="Pine #101",
                resident_name="Alex Kim",
                issue_title="Gas smell near stove",
                description="Active emergency ticket past 2h SLA.",
                urgency="emergency",
                trade_category="plumbing",
                ai_guidance="[mock] Dispatch emergency crew.",
                status="triaged",
                created_at=now - timedelta(hours=3, minutes=30),
            )
            old_urg = MaintenanceTicket(
                unit_label="Pine #205",
                resident_name="Morgan Lee",
                issue_title="No hot water",
                description="Water heater pilot out past 12h SLA.",
                urgency="urgent",
                trade_category="plumbing",
                ai_guidance="[mock] Dispatch plumber.",
                status="triaged",
                created_at=now - timedelta(hours=15),
            )
            db.add_all([old_emg, old_urg])
            await db.flush()
            # 2. Seed a 90d-window lease (in addition to seeded 19d and 44d leases)
            lease_90 = LeaseRecord(
                unit_label="Spruce #501",
                resident_name="Casey Rivera",
                monthly_rent=2400.0,
                days_to_expiry=78,
                balance_due=0.0,
                renewal_status="upcoming_90d",
            )
            # 3. Seed overdue draft inspection (60h old) and stale vendor quote (30h old)
            overdue_insp = InspectionChecklist(
                unit_label="Oakwood #2A",
                inspection_type="move_out",
                items_checked=10,
                defects_found=1,
                proposed_deduction_usd=120.0,
                condition_notes="Pending final walkthrough sign-off.",
                status="draft",
                created_at=now - timedelta(hours=60),
            )
            stale_quote = VendorQuote(
                ticket_id=old_emg.id,
                vendor_name="Metro Mechanical Corp",
                trade_category="plumbing",
                quote_amount=390.0,
                eta_hours=3,
                warranty_days=180,
                status="submitted",
                created_at=now - timedelta(hours=30),
            )
            db.add_all([lease_90, overdue_insp, stale_quote])
            await db.commit()

            # Task 1: Maintenance SLA escalation sweep
            maint_res = await run_maintenance_sla_sweep(db, now=now)
            assert maint_res["status"] == "ok"
            assert maint_res["breached_count"] == 2
            assert set(maint_res["escalated_ticket_ids"]) == {old_emg.id, old_urg.id}

            # Task 2: 30/60/90-day lease renewal window check
            lease_res = await run_lease_renewal_window_check(db, now=now)
            assert lease_res["status"] == "ok"
            assert lease_res["buckets"] == {"30d": 1, "60d": 1, "90d": 1}
            # Seeded Cedar Court #108 (19d) lacks a renewal notice, so one HITL draft is queued
            assert lease_res["notices_drafted"] == 1
            # Re-running is idempotent
            lease_res_second = await run_lease_renewal_window_check(db, now=now)
            assert lease_res_second["notices_drafted"] == 0

            # Task 3: Turnover inspection & vendor quote SLA sweep
            turnover_res = await run_turnover_and_quote_sla_sweep(db, now=now)
            assert turnover_res["status"] == "ok"
            assert overdue_insp.id in turnover_res["overdue_inspection_ids"]
            assert stale_quote.id in turnover_res["stale_quote_ids"]

            # Task 4: SHA-256 audit-chain integrity verification
            audit_res = await run_audit_chain_integrity_verify(db, now=now)
            assert audit_res["status"] == "ok"
            assert audit_res["valid"] is True
            assert audit_res["broken_at_sequence"] is None
            assert audit_res["total_entries"] >= 5


async def test_worker_api_rbac_and_offline_celery_eager_dispatch(tmp_path: Path) -> None:
    async with _app_and_client(
        tmp_path,
        db_name="rbac_eager.db",
        task_execution_mode="celery",
        celery_task_always_eager=True,
        worker_admin_token="ops-secret-token-v12",
    ) as (_app, client, db_url):
        # Missing token -> 401
        no_tok = await client.post(
            "/api/v1/workers/tasks/maintenance_sla_sweep/run",
            headers={"X-User-Role": "admin"},
        )
        assert no_tok.status_code == 401

        # Valid token, missing role -> 403
        no_role = await client.post(
            "/api/v1/workers/tasks/maintenance_sla_sweep/run",
            headers={"X-Worker-Token": "ops-secret-token-v12"},
        )
        assert no_role.status_code == 403

        # Valid token, unauthorized role -> 403
        bad_role = await client.post(
            "/api/v1/workers/tasks/maintenance_sla_sweep/run",
            headers={
                "Authorization": "Bearer ops-secret-token-v12",
                "X-User-Role": "resident",
            },
        )
        assert bad_role.status_code == 403

        # Unknown task key -> 404
        unknown = await client.post(
            "/api/v1/workers/tasks/nonexistent_sweep/run",
            headers={
                "X-Worker-Token": "ops-secret-token-v12",
                "X-User-Role": "ops_admin",
            },
        )
        assert unknown.status_code == 404

        # Authorized Celery eager execution via API
        eager_run = await client.post(
            "/api/v1/workers/tasks/audit_chain_integrity_verify/run",
            headers={
                "X-Worker-Token": "ops-secret-token-v12",
                "X-User-Role": "property_manager",
            },
        )
        assert eager_run.status_code == 200
        body = eager_run.json()
        assert body["execution_mode"] == "celery_eager"
        assert body["status"] == "ok"
        assert body["task_id"]
        assert body["triggered_by_role"] == "property_manager"
        assert body["result"]["valid"] is True

        # Inline override via request body
        inline_run = await client.post(
            "/api/v1/workers/tasks/lease_renewal_window_check/run",
            json={"mode": "inline"},
            headers={
                "Authorization": "Bearer ops-secret-token-v12",
                "X-User-Role": "admin",
            },
        )
        assert inline_run.status_code == 200
        assert inline_run.json()["execution_mode"] == "inline"
        assert inline_run.json()["status"] == "ok"

        # Direct offline Celery .delay() verification across all 4 Celery task handles
        prev_eager = bool(celery_app.conf.task_always_eager)
        celery_app.conf.task_always_eager = True
        try:
            r1 = maintenance_sla_sweep_task.delay(database_url=db_url).get()
            r2 = lease_renewal_window_check_task.delay(database_url=db_url).get()
            r3 = turnover_and_quote_sla_sweep_task.delay(database_url=db_url).get()
            r4 = audit_chain_integrity_verify_task.delay(database_url=db_url).get()
        finally:
            celery_app.conf.task_always_eager = prev_eager

        assert r1["task_key"] == "maintenance_sla_sweep"
        assert r2["task_key"] == "lease_renewal_window_check"
        assert r3["task_key"] == "turnover_and_quote_sla_sweep"
        assert r4["task_key"] == "audit_chain_integrity_verify"
        assert r4["valid"] is True


async def test_prometheus_metrics_rate_limit_exemption_and_live_tamper_gauge(
    tmp_path: Path,
) -> None:
    async with _app_and_client(
        tmp_path,
        db_name="metrics_tamper.db",
        rate_limit_enabled=True,
        rate_limit_requests_per_minute=20,
    ) as (app, client, _db_url):
        # Drive HITL 409 block -> approve -> send and a worker run to populate counters
        notices = (await client.get("/api/v1/leases/notices")).json()
        notice_id = notices[0]["id"]
        notice_type = notices[0]["notice_type"]

        blocked = await client.post(f"/api/v1/leases/notices/{notice_id}/send")
        assert blocked.status_code == 409

        approved = await client.post(
            f"/api/v1/leases/notices/{notice_id}/approve",
            json={"approved_by": "Regional Property Manager"},
        )
        assert approved.status_code == 200

        sent = await client.post(f"/api/v1/leases/notices/{notice_id}/send")
        assert sent.status_code == 200

        worker_res = await client.post(
            "/api/v1/workers/tasks/maintenance_sla_sweep/run",
            headers={"X-User-Role": "admin"},
        )
        assert worker_res.status_code == 200

        metrics_resp = await client.get("/metrics")
        assert metrics_resp.status_code == 200
        assert "text/plain" in metrics_resp.headers["content-type"]
        assert "version=0.0.4" in metrics_resp.headers["content-type"]
        text_body = metrics_resp.text

        assert "property_ops_http_requests_total{" in text_body
        assert "property_ops_http_request_duration_seconds_bucket{" in text_body
        assert "property_ops_emergency_work_orders 1.0" in text_body
        assert 'property_ops_lease_renewals_window{window="30d"} 1.0' in text_body
        assert 'property_ops_lease_renewals_window{window="60d"} 2.0' in text_body
        assert 'property_ops_lease_renewals_window{window="90d"} 2.0' in text_body
        assert (
            f'property_ops_hitl_notice_approvals_total{{action="blocked_409",'
            f'notice_type="{notice_type}"}} 1.0'
        ) in text_body
        assert (
            f'property_ops_hitl_notice_approvals_total{{action="approved",'
            f'notice_type="{notice_type}"}} 1.0'
        ) in text_body
        assert (
            f'property_ops_hitl_notice_approvals_total{{action="sent",'
            f'notice_type="{notice_type}"}} 1.0'
        ) in text_body
        assert (
            'property_ops_worker_runs_total{status="ok",task_key="maintenance_sla_sweep"} 1.0'
        ) in text_body
        assert "property_ops_audit_chain_valid 1.0" in text_body

        # Live tamper check: directly mutate audit_logs summary in SQL and verify gauge flips to 0.0
        session_factory = app.state.session_factory  # type: ignore[attr-defined]
        async with session_factory() as db:
            await db.execute(
                text("UPDATE audit_logs SET summary = 'TAMPERED_RECORD' WHERE sequence_num = 1")
            )
            await db.commit()

        tampered_metrics = await client.get("/metrics")
        assert tampered_metrics.status_code == 200
        assert "property_ops_audit_chain_valid 0.0" in tampered_metrics.text

        tampered_worker = await client.post(
            "/api/v1/workers/tasks/audit_chain_integrity_verify/run",
            headers={"X-User-Role": "admin"},
        )
        assert tampered_worker.status_code == 200
        assert tampered_worker.json()["status"] == "tamper_detected"
        assert tampered_worker.json()["result"]["valid"] is False
        assert tampered_worker.json()["result"]["broken_at_sequence"] == 1


async def test_metrics_endpoint_is_exempt_from_rate_limiting(tmp_path: Path) -> None:
    async with _app_and_client(
        tmp_path,
        db_name="ratelimit.db",
        rate_limit_enabled=True,
        rate_limit_requests_per_minute=2,
    ) as (_app, client, _db_url):
        assert (await client.get("/api/v1/dashboard/summary")).status_code == 200
        assert (await client.get("/api/v1/dashboard/summary")).status_code == 200
        limited = await client.get("/api/v1/dashboard/summary")
        assert limited.status_code == 429

        # /metrics must remain completely exempt from rate limiting
        for _ in range(5):
            m = await client.get("/metrics")
            assert m.status_code == 200
            assert "property_ops_audit_chain_valid 1.0" in m.text
