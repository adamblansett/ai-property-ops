import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utc_now() -> datetime:
    return datetime.now(UTC)


class MaintenanceTicket(Base):
    """Resident maintenance work order with triage urgency and trade routing."""

    __tablename__ = "maintenance_tickets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    unit_label: Mapped[str] = mapped_column(String(64), index=True)
    resident_name: Mapped[str] = mapped_column(String(120))
    issue_title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text)
    urgency: Mapped[str] = mapped_column(String(24), index=True)
    trade_category: Mapped[str] = mapped_column(String(48))
    ai_guidance: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="triaged", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)
