from datetime import datetime

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit_event
from app.core.database import get_db
from app.inspections.models import InspectionChecklist

router = APIRouter(prefix="/inspections", tags=["inspections"])


class InspectionCreateIn(BaseModel):
    unit_label: str = Field(..., min_length=2, max_length=64)
    inspection_type: str = Field(default="move_out")
    items_checked: int = Field(default=18, ge=1)
    defects_found: int = Field(default=0, ge=0)
    proposed_deduction_usd: float = Field(default=0.0, ge=0.0)
    condition_notes: str = Field(..., min_length=4)


class InspectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    unit_label: str
    inspection_type: str
    items_checked: int
    defects_found: int
    proposed_deduction_usd: float
    condition_notes: str
    status: str
    created_at: datetime


@router.get("", response_model=list[InspectionOut])
async def list_inspections(db: AsyncSession = Depends(get_db)) -> list[InspectionOut]:
    """List move-in and move-out turnover inspections."""
    rows = (
        (
            await db.execute(
                select(InspectionChecklist).order_by(InspectionChecklist.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return [InspectionOut.model_validate(r) for r in rows]


@router.post("", response_model=InspectionOut, status_code=status.HTTP_201_CREATED)
async def create_inspection(
    payload: InspectionCreateIn, db: AsyncSession = Depends(get_db)
) -> InspectionOut:
    """Record a turnover inspection checklist with condition evidence notes."""
    rec = InspectionChecklist(
        unit_label=payload.unit_label.strip(),
        inspection_type=payload.inspection_type.strip(),
        items_checked=payload.items_checked,
        defects_found=payload.defects_found,
        proposed_deduction_usd=round(payload.proposed_deduction_usd, 2),
        condition_notes=payload.condition_notes.strip(),
        status="completed",
    )
    db.add(rec)
    await db.flush()
    await record_audit_event(
        db,
        actor="property-inspector",
        action="inspection_logged",
        entity_type="inspection",
        entity_id=rec.id,
        summary=f"Logged {rec.inspection_type} inspection for {rec.unit_label}",
        metadata={"defects": rec.defects_found, "deduction": rec.proposed_deduction_usd},
    )
    await db.commit()
    await db.refresh(rec)
    return InspectionOut.model_validate(rec)
