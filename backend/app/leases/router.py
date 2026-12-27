from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit_event
from app.core.database import get_db
from app.core.telemetry import PropertyOpsTelemetry
from app.leases.models import LeaseRecord, TenantNotice

router = APIRouter(prefix="/leases", tags=["leases"])


class LeaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    unit_label: str
    resident_name: str
    monthly_rent: float
    days_to_expiry: int
    balance_due: float
    renewal_status: str
    created_at: datetime


class TenantNoticeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    unit_label: str
    resident_name: str
    notice_type: str
    subject: str
    body_preview: str
    status: str
    approved_by: str | None
    approved_at: datetime | None
    sent_at: datetime | None
    created_at: datetime


class ApproveNoticeIn(BaseModel):
    approved_by: str = Field(..., min_length=2, max_length=120)


@router.get("", response_model=list[LeaseOut])
async def list_leases(db: AsyncSession = Depends(get_db)) -> list[LeaseOut]:
    """List leases ordered by earliest expiration first."""
    rows = (
        (await db.execute(select(LeaseRecord).order_by(LeaseRecord.days_to_expiry.asc())))
        .scalars()
        .all()
    )
    return [LeaseOut.model_validate(r) for r in rows]


@router.get("/notices", response_model=list[TenantNoticeOut])
async def list_notices(db: AsyncSession = Depends(get_db)) -> list[TenantNoticeOut]:
    """List drafted formal tenant notices and HITL approval state."""
    rows = (
        (await db.execute(select(TenantNotice).order_by(TenantNotice.created_at.desc())))
        .scalars()
        .all()
    )
    return [TenantNoticeOut.model_validate(r) for r in rows]


@router.post("/notices/{notice_id}/approve", response_model=TenantNoticeOut)
async def approve_notice(
    notice_id: str,
    payload: ApproveNoticeIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> TenantNoticeOut:
    """Grant explicit Property Manager HITL sign-off for a resident notice."""
    notice = (
        await db.execute(select(TenantNotice).where(TenantNotice.id == notice_id))
    ).scalar_one_or_none()
    if notice is None:
        raise HTTPException(status_code=404, detail="Tenant notice not found")
    notice.status = "approved"
    notice.approved_by = payload.approved_by.strip()
    notice.approved_at = datetime.now(UTC)
    await record_audit_event(
        db,
        actor=notice.approved_by,
        action="tenant_notice_approved",
        entity_type="tenant_notice",
        entity_id=notice.id,
        summary=f"Approved {notice.notice_type} notice for {notice.unit_label}",
    )
    await db.commit()
    await db.refresh(notice)
    telemetry: PropertyOpsTelemetry | None = getattr(request.app.state, "telemetry", None)
    if telemetry is not None:
        telemetry.record_hitl_notice_action(action="approved", notice_type=notice.notice_type)
    return TenantNoticeOut.model_validate(notice)


@router.post("/notices/{notice_id}/send", response_model=TenantNoticeOut)
async def send_notice(
    notice_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> TenantNoticeOut:
    """Send an approved notice; blocks with HTTP 409 if HITL manager sign-off is missing."""
    notice = (
        await db.execute(select(TenantNotice).where(TenantNotice.id == notice_id))
    ).scalar_one_or_none()
    if notice is None:
        raise HTTPException(status_code=404, detail="Tenant notice not found")
    telemetry: PropertyOpsTelemetry | None = getattr(request.app.state, "telemetry", None)
    if notice.status != "approved" or not notice.approved_by:
        if telemetry is not None:
            telemetry.record_hitl_notice_action(
                action="blocked_409", notice_type=notice.notice_type
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "HITL property-manager approval required before sending formal "
                f"'{notice.notice_type}' notice to {notice.unit_label}."
            ),
        )
    notice.status = "sent"
    notice.sent_at = datetime.now(UTC)
    await record_audit_event(
        db,
        actor=notice.approved_by,
        action="tenant_notice_sent",
        entity_type="tenant_notice",
        entity_id=notice.id,
        summary=f"Dispatched {notice.notice_type} notice to {notice.unit_label}",
    )
    await db.commit()
    await db.refresh(notice)
    if telemetry is not None:
        telemetry.record_hitl_notice_action(action="sent", notice_type=notice.notice_type)
    return TenantNoticeOut.model_validate(notice)
