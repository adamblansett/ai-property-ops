from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit_event
from app.core.database import get_db
from app.core.llm import LLMRequest, LLMRouter
from app.maintenance.models import MaintenanceTicket

router = APIRouter(prefix="/maintenance", tags=["maintenance"])


class TicketCreateIn(BaseModel):
    unit_label: str = Field(..., min_length=2, max_length=64)
    resident_name: str = Field(..., min_length=2, max_length=120)
    issue_title: str = Field(..., min_length=3, max_length=160)
    description: str = Field(..., min_length=5)


class TicketOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    unit_label: str
    resident_name: str
    issue_title: str
    description: str
    urgency: str
    trade_category: str
    ai_guidance: str
    status: str
    created_at: datetime


def _classify_ticket(text: str) -> tuple[str, str]:
    lower = text.lower()
    if any(k in lower for k in ("burst", "flood", "gas", "fire", "no heat", "sewage")):
        urgency = "emergency"
    elif any(k in lower for k in ("hvac", "ac", "leak", "breaker", "lockout", "hot water")):
        urgency = "urgent"
    else:
        urgency = "routine"

    if any(k in lower for k in ("pipe", "leak", "plumb", "drain", "faucet", "water")):
        trade = "plumbing"
    elif any(k in lower for k in ("hvac", "ac", "furnace", "heat", "thermostat")):
        trade = "hvac"
    elif any(k in lower for k in ("outlet", "breaker", "wiring", "light")):
        trade = "electrical"
    else:
        trade = "general_maintenance"
    return urgency, trade


@router.get("", response_model=list[TicketOut])
async def list_tickets(db: AsyncSession = Depends(get_db)) -> list[TicketOut]:
    """List resident maintenance tickets ordered newest first."""
    rows = (
        (await db.execute(select(MaintenanceTicket).order_by(MaintenanceTicket.created_at.desc())))
        .scalars()
        .all()
    )
    return [TicketOut.model_validate(r) for r in rows]


@router.post("/triage", response_model=TicketOut, status_code=status.HTTP_201_CREATED)
async def triage_ticket(
    payload: TicketCreateIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> TicketOut:
    """Create and AI-triage a maintenance work order by urgency and trade."""
    combined = f"{payload.issue_title} {payload.description}"
    urgency, trade = _classify_ticket(combined)
    llm_router: LLMRouter = request.app.state.llm_router
    llm_res = await llm_router.generate(
        LLMRequest(
            task="maintenance_triage",
            system_prompt="You are a property ops coordinator. Triage repairs safely.",
            user_prompt=combined,
            context={"description": combined},
        )
    )
    ticket = MaintenanceTicket(
        unit_label=payload.unit_label.strip(),
        resident_name=payload.resident_name.strip(),
        issue_title=payload.issue_title.strip(),
        description=payload.description.strip(),
        urgency=urgency,
        trade_category=trade,
        ai_guidance=f"[{llm_res.provider}] {llm_res.content}",
        status="triaged",
    )
    db.add(ticket)
    await db.flush()
    await record_audit_event(
        db,
        actor="ai-property-ops-triage",
        action="ticket_triaged",
        entity_type="maintenance_ticket",
        entity_id=ticket.id,
        summary=f"Triaged {ticket.unit_label} '{ticket.issue_title}' as {urgency}/{trade}",
        metadata={"urgency": urgency, "trade": trade},
    )
    await db.commit()
    await db.refresh(ticket)
    return TicketOut.model_validate(ticket)


@router.post("/{ticket_id}/resolve", response_model=TicketOut)
async def resolve_ticket(ticket_id: str, db: AsyncSession = Depends(get_db)) -> TicketOut:
    """Mark a maintenance work order resolved."""
    ticket = (
        await db.execute(select(MaintenanceTicket).where(MaintenanceTicket.id == ticket_id))
    ).scalar_one_or_none()
    if ticket is None:
        raise HTTPException(status_code=404, detail="Maintenance ticket not found")
    ticket.status = "resolved"
    await record_audit_event(
        db,
        actor="property-ops-coordinator",
        action="ticket_resolved",
        entity_type="maintenance_ticket",
        entity_id=ticket.id,
        summary=f"Resolved work order on {ticket.unit_label}",
    )
    await db.commit()
    await db.refresh(ticket)
    return TicketOut.model_validate(ticket)
