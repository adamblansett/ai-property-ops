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
