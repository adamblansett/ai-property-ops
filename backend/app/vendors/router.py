from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit_event
from app.core.database import get_db
from app.vendors.models import VendorQuote, WorkOrderDispatch

router = APIRouter(prefix="/vendors", tags=["vendors"])


class VendorQuoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    ticket_id: str
    vendor_name: str
    trade_category: str
    quote_amount: float
    eta_hours: int
    warranty_days: int
    status: str
    created_at: datetime


class DispatchIn(BaseModel):
    scheduled_window: str = Field(default="Tomorrow 09:00-12:00", min_length=3, max_length=80)
    notes: str = Field(default="Resident entry notice authorized.")


class DispatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    ticket_id: str
    quote_id: str
    vendor_name: str
    scheduled_window: str
    notes: str
    status: str
    dispatched_at: datetime


@router.get("/quotes", response_model=list[VendorQuoteOut])
async def list_quotes(db: AsyncSession = Depends(get_db)) -> list[VendorQuoteOut]:
    """List submitted vendor quotes ordered by lowest cost first."""
    rows = (
        (await db.execute(select(VendorQuote).order_by(VendorQuote.quote_amount.asc())))
        .scalars()
        .all()
    )
    return [VendorQuoteOut.model_validate(r) for r in rows]


@router.get("/dispatches", response_model=list[DispatchOut])
async def list_dispatches(db: AsyncSession = Depends(get_db)) -> list[DispatchOut]:
    """List dispatched vendor work orders."""
    rows = (
        (
            await db.execute(
                select(WorkOrderDispatch).order_by(WorkOrderDispatch.dispatched_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return [DispatchOut.model_validate(r) for r in rows]


@router.post(
    "/quotes/{quote_id}/dispatch",
    response_model=DispatchOut,
    status_code=status.HTTP_201_CREATED,
)
async def dispatch_vendor_quote(
    quote_id: str,
    payload: DispatchIn,
    db: AsyncSession = Depends(get_db),
) -> DispatchOut:
    """Award a vendor quote and dispatch a scheduled work order."""
    quote = (
        await db.execute(select(VendorQuote).where(VendorQuote.id == quote_id))
    ).scalar_one_or_none()
    if quote is None:
        raise HTTPException(status_code=404, detail="Vendor quote not found")
    quote.status = "awarded"
    dispatch = WorkOrderDispatch(
        ticket_id=quote.ticket_id,
        quote_id=quote.id,
        vendor_name=quote.vendor_name,
        scheduled_window=payload.scheduled_window.strip(),
        notes=payload.notes.strip(),
        status="dispatched",
    )
    db.add(dispatch)
    await db.flush()
    await record_audit_event(
        db,
        actor="property-ops-coordinator",
        action="vendor_dispatched",
        entity_type="work_order_dispatch",
        entity_id=dispatch.id,
        summary=f"Dispatched {dispatch.vendor_name} (${quote.quote_amount:.2f})",
        metadata={"quote_id": quote.id, "amount": quote.quote_amount},
    )
    await db.commit()
    await db.refresh(dispatch)
    return DispatchOut.model_validate(dispatch)
