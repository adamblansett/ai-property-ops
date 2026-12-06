from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.audit import record_audit_event
from app.core.config import Settings
from app.inspections.models import InspectionChecklist
from app.leases.models import LeaseRecord, TenantNotice
from app.maintenance.models import MaintenanceTicket
from app.vendors.models import VendorQuote


async def seed_demo_data(
    session_factory: async_sessionmaker[AsyncSession], _settings: Settings
) -> None:
    """Idempotently populate property maintenance, quotes, leases, notices, and inspections."""
    async with session_factory() as db:
        count = (
            await db.execute(select(func.count()).select_from(MaintenanceTicket))
        ).scalar_one()
        if count > 0:
            return

        t1 = MaintenanceTicket(
            unit_label="Oakwood #4B",
            resident_name="Jordan Alvarez",
            issue_title="Burst water supply valve under kitchen sink",
            description="Water leaking onto cabinet floor; main shutoff closed.",
            urgency="emergency",
            trade_category="plumbing",
            ai_guidance=(
                "[mock] Emergency hazard: dispatch licensed emergency trade within 2 hours."
            ),
            status="triaged",
        )
        t2 = MaintenanceTicket(
            unit_label="Maple Lofts #210",
            resident_name="Priya Nair",
            issue_title="AC condenser blowing warm air",
            description="Thermostat set to 68F; indoor temp holding at 81F.",
            urgency="urgent",
            trade_category="hvac",
            ai_guidance="[mock] Urgent HVAC ticket: dispatch HVAC technician within 24 hours.",
            status="triaged",
        )
        db.add_all([t1, t2])
        await db.flush()

        q1 = VendorQuote(
            ticket_id=t1.id,
            vendor_name="RapidFlow Plumbing LLC",
            trade_category="plumbing",
            quote_amount=285.0,
            eta_hours=2,
            warranty_days=180,
            status="submitted",
        )
        q2 = VendorQuote(
            ticket_id=t2.id,
            vendor_name="Summit Climate Control",
            trade_category="hvac",
            quote_amount=420.0,
            eta_hours=6,
            warranty_days=365,
            status="submitted",
        )
        db.add_all([q1, q2])

        l1 = LeaseRecord(
            unit_label="Oakwood #4B",
            resident_name="Jordan Alvarez",
            monthly_rent=2250.0,
            days_to_expiry=44,
            balance_due=0.0,
            renewal_status="renewal_window",
        )
        l2 = LeaseRecord(
            unit_label="Cedar Court #108",
            resident_name="Devon Mercer",
            monthly_rent=1980.0,
            days_to_expiry=19,
            balance_due=1980.0,
            renewal_status="delinquent_review",
        )
        db.add_all([l1, l2])

        n1 = TenantNotice(
            unit_label="Cedar Court #108",
            resident_name="Devon Mercer",
            notice_type="3_day_cure_or_quit",
            subject="Past-Due Balance Notice — Cedar Court #108",
            body_preview=(
                "Formal balance notice for $1,980.00 pending property-manager HITL verification."
            ),
            status="pending_approval",
        )
        n2 = TenantNotice(
            unit_label="Oakwood #4B",
            resident_name="Jordan Alvarez",
            notice_type="60_day_renewal_offer",
            subject="Lease Renewal Options — Oakwood #4B",
            body_preview="12-month renewal rate proposal ($2,315/mo) queued for manager sign-off.",
            status="pending_approval",
        )
        db.add_all([n1, n2])

        i1 = InspectionChecklist(
            unit_label="Maple Lofts #115",
            inspection_type="move_out",
            items_checked=24,
            defects_found=2,
            proposed_deduction_usd=165.0,
            condition_notes=(
                "Bedroom carpet steam cleaning ($110) and blind slat replacement ($55)."
            ),
            status="completed",
        )
        db.add(i1)
        await db.flush()

        await record_audit_event(
            db,
            actor="ai-property-ops-bootstrap",
            action="portfolio_seeded",
            entity_type="maintenance_ticket",
            entity_id=t1.id,
            summary="Initialized work orders, vendor bids, lease renewals, notices, and turnover.",
        )
        await db.commit()
