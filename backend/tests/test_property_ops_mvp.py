import hashlib
import hmac
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.core.pii import redact_pii
from app.main import create_app


@asynccontextmanager
async def _client(tmp_path: Path) -> AsyncIterator[AsyncClient]:
    db_file = tmp_path / "ai_property_ops_test.db"
    cfg = Settings(
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        auto_seed_demo_data=True,
    )
    app = create_app(cfg)
    transport = ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        yield client


async def test_property_ops_triage_vendor_and_inspection(tmp_path: Path) -> None:
    async with _client(tmp_path) as client:
        summary = await client.get("/api/v1/dashboard/summary")
        assert summary.status_code == 200
        assert summary.json()["open_tickets"] == 2
        assert summary.json()["pending_hitl_notices"] == 2

        triaged = await client.post(
            "/api/v1/maintenance/triage",
            json={
                "unit_label": "Elm #3A",
                "resident_name": "Samira Patel",
                "issue_title": "No heat in unit",
                "description": "Furnace igniter failed overnight.",
            },
        )
        assert triaged.status_code == 201
        assert triaged.json()["urgency"] == "emergency"
        assert triaged.json()["trade_category"] == "hvac"

        quotes = (await client.get("/api/v1/vendors/quotes")).json()
        dispatched = await client.post(
            f"/api/v1/vendors/quotes/{quotes[0]['id']}/dispatch",
            json={"scheduled_window": "Today 14:00-16:00", "notes": "Master key approved"},
        )
        assert dispatched.status_code == 201
        assert dispatched.json()["status"] == "dispatched"


async def test_property_ops_hitl_notice_gate_and_audit(tmp_path: Path) -> None:
    async with _client(tmp_path) as client:
        notices = (await client.get("/api/v1/leases/notices")).json()
        notice_id = notices[0]["id"]

        blocked = await client.post(f"/api/v1/leases/notices/{notice_id}/send")
        assert blocked.status_code == 409

        approved = await client.post(
            f"/api/v1/leases/notices/{notice_id}/approve",
            json={"approved_by": "Regional Property Manager"},
        )
        assert approved.status_code == 200
        assert approved.json()["status"] == "approved"

        sent = await client.post(f"/api/v1/leases/notices/{notice_id}/send")
        assert sent.status_code == 200
        assert sent.json()["status"] == "sent"

        insp = await client.post(
            "/api/v1/inspections",
            json={
                "unit_label": "Birch #204",
                "inspection_type": "move_out",
                "items_checked": 20,
                "defects_found": 1,
                "proposed_deduction_usd": 95.0,
                "condition_notes": "Wall patch needed in living room.",
            },
        )
        assert insp.status_code == 201

        verify = (await client.get("/api/v1/audit/verify")).json()
        assert verify["valid"] is True
        assert verify["total_entries"] >= 4


def test_property_ops_resident_pii_redaction() -> None:
    sample = "Resident jane.doe@example.com phone 555-321-9876 SSN 123-45-6789"
    res = redact_pii(sample)
    assert res.redactions_count == 3
    assert "[REDACTED_EMAIL]" in res.redacted_text
    assert "[REDACTED_PHONE]" in res.redacted_text
    assert "[REDACTED_SSN]" in res.redacted_text


async def test_property_ops_v11_intake_webhook_hmac_sla_and_capex(tmp_path: Path) -> None:
    db_file = tmp_path / "ai_prop_webhook.db"
    cfg = Settings(
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        auto_seed_demo_data=True,
        intake_webhook_secret="prop-webhook-secret-123",
        capex_approval_threshold_usd=500.0,
    )
    app = create_app(cfg)
    transport = ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        emergency_payload = {
            "channel": "sms_gateway",
            "unit_label": "Oak #102",
            "resident_name": "Marcus Reed",
            "issue_title": "Burst pipe under kitchen sink",
            "description": "Active water leak flooding kitchen floor.",
            "estimated_cost_usd": 850.0,
            "sla_hours_elapsed": 3.5,
        }
        raw_emg = json.dumps(emergency_payload).encode("utf-8")
        bad_sig = await client.post(
            "/api/v1/maintenance/webhooks/intake",
            content=raw_emg,
            headers={"Content-Type": "application/json", "X-PropOps-Signature-256": "sha256=bad"},
        )
        assert bad_sig.status_code == 401

        sig1 = "sha256=" + hmac.new(
            b"prop-webhook-secret-123", raw_emg, hashlib.sha256
        ).hexdigest()
        res1 = await client.post(
            "/api/v1/maintenance/webhooks/intake",
            content=raw_emg,
            headers={"Content-Type": "application/json", "X-PropOps-Signature-256": sig1},
        )
        assert res1.status_code == 201
        d1 = res1.json()
        assert d1["urgency"] == "emergency"
        assert d1["trade_category"] == "plumbing"
        assert d1["sla_breached"] is True
        assert d1["escalated"] is True
        assert d1["requires_owner_capex_approval"] is True

        routine_payload = {
            "channel": "resident_portal",
            "unit_label": "Cedar #4B",
            "resident_name": "Elena Vance",
            "issue_title": "Loose closet hinge",
            "description": "Cabinet door hinge needs tightening.",
            "estimated_cost_usd": 75.0,
            "sla_hours_elapsed": 4.0,
        }
        raw_rtn = json.dumps(routine_payload).encode("utf-8")
        sig2 = "sha256=" + hmac.new(
            b"prop-webhook-secret-123", raw_rtn, hashlib.sha256
        ).hexdigest()
        res2 = await client.post(
            "/api/v1/maintenance/webhooks/intake",
            content=raw_rtn,
            headers={"Content-Type": "application/json", "X-PropOps-Signature-256": sig2},
        )
        assert res2.status_code == 201
        d2 = res2.json()
        assert d2["urgency"] == "routine"
        assert d2["sla_breached"] is False
        assert d2["escalated"] is False
        assert d2["requires_owner_capex_approval"] is False
