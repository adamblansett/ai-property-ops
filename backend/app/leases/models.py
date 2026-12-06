import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utc_now() -> datetime:
    return datetime.now(UTC)


class LeaseRecord(Base):
    """Residential/commercial lease renewal pipeline record."""

    __tablename__ = "lease_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    unit_label: Mapped[str] = mapped_column(String(64), index=True)
    resident_name: Mapped[str] = mapped_column(String(120))
    monthly_rent: Mapped[float] = mapped_column(Float)
    days_to_expiry: Mapped[int] = mapped_column(Integer)
    balance_due: Mapped[float] = mapped_column(Float, default=0.0)
    renewal_status: Mapped[str] = mapped_column(String(32), default="renewal_window", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)


class TenantNotice(Base):
    """Formal lease, delinquency, or legal notice gated by HITL manager approval."""

    __tablename__ = "tenant_notices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    unit_label: Mapped[str] = mapped_column(String(64), index=True)
    resident_name: Mapped[str] = mapped_column(String(120))
    notice_type: Mapped[str] = mapped_column(String(48), index=True)
    subject: Mapped[str] = mapped_column(String(160))
    body_preview: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="pending_approval", index=True)
    approved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)
