import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utc_now() -> datetime:
    return datetime.now(UTC)


class VendorQuote(Base):
    """Competitive vendor bid linked to a maintenance work order."""

    __tablename__ = "vendor_quotes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    ticket_id: Mapped[str] = mapped_column(String(64), index=True)
    vendor_name: Mapped[str] = mapped_column(String(120))
    trade_category: Mapped[str] = mapped_column(String(48))
    quote_amount: Mapped[float] = mapped_column(Float)
    eta_hours: Mapped[int] = mapped_column(Integer)
    warranty_days: Mapped[int] = mapped_column(Integer, default=90)
    status: Mapped[str] = mapped_column(String(24), default="submitted", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)


class WorkOrderDispatch(Base):
    """Dispatched vendor engagement for an approved quote."""

    __tablename__ = "work_order_dispatches"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    ticket_id: Mapped[str] = mapped_column(String(64), index=True)
    quote_id: Mapped[str] = mapped_column(String(64), index=True)
    vendor_name: Mapped[str] = mapped_column(String(120))
    scheduled_window: Mapped[str] = mapped_column(String(80))
    notes: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="dispatched", index=True)
    dispatched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)
