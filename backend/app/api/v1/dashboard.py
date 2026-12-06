from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.inspections.models import InspectionChecklist
from app.leases.models import LeaseRecord, TenantNotice
from app.maintenance.models import MaintenanceTicket
from app.vendors.models import VendorQuote

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


class DashboardSummary(BaseModel):
    open_tickets: int
    emergency_tickets: int
    pending_quotes: int
    expiring_leases_60d: int
    pending_hitl_notices: int
    sent_notices: int
    completed_inspections: int
    total_proposed_deductions_usd: float


@router.get("/summary", response_model=DashboardSummary)
async def get_dashboard_summary(db: AsyncSession = Depends(get_db)) -> DashboardSummary:
    """Return portfolio KPIs for the AI Property Operations Coordinator."""
    open_tickets = (
        await db.execute(
            select(func.count())
            .select_from(MaintenanceTicket)
            .where(MaintenanceTicket.status != "resolved")
        )
    ).scalar_one()
    emergency_tickets = (
        await db.execute(
            select(func.count())
            .select_from(MaintenanceTicket)
            .where(MaintenanceTicket.urgency == "emergency")
        )
    ).scalar_one()
    pending_quotes = (
        await db.execute(
            select(func.count())
            .select_from(VendorQuote)
            .where(VendorQuote.status == "submitted")
        )
    ).scalar_one()
    expiring = (
        await db.execute(
            select(func.count())
            .select_from(LeaseRecord)
            .where(LeaseRecord.days_to_expiry <= 60)
        )
    ).scalar_one()
    pending_notices = (
        await db.execute(
            select(func.count())
            .select_from(TenantNotice)
            .where(TenantNotice.status == "pending_approval")
        )
    ).scalar_one()
    sent_notices = (
        await db.execute(
            select(func.count())
            .select_from(TenantNotice)
            .where(TenantNotice.status == "sent")
        )
    ).scalar_one()
    inspections = (await db.execute(select(InspectionChecklist))).scalars().all()
    total_deduction = round(sum(i.proposed_deduction_usd for i in inspections), 2)

    return DashboardSummary(
        open_tickets=open_tickets,
        emergency_tickets=emergency_tickets,
        pending_quotes=pending_quotes,
        expiring_leases_60d=expiring,
        pending_hitl_notices=pending_notices,
        sent_notices=sent_notices,
        completed_inspections=len(inspections),
        total_proposed_deductions_usd=total_deduction,
    )
