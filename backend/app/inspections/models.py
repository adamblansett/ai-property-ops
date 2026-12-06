import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utc_now() -> datetime:
    return datetime.now(UTC)


class InspectionChecklist(Base):
    """Move-in / move-out turnover inspection summary and deposit calculation."""

    __tablename__ = "inspection_checklists"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    unit_label: Mapped[str] = mapped_column(String(64), index=True)
    inspection_type: Mapped[str] = mapped_column(String(24), index=True)
    items_checked: Mapped[int] = mapped_column(Integer)
    defects_found: Mapped[int] = mapped_column(Integer, default=0)
    proposed_deduction_usd: Mapped[float] = mapped_column(Float, default=0.0)
    condition_notes: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)
