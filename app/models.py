"""ORM models."""

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import CheckConstraint, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Expense(Base):
    """An expense submitted for approval, normalised to INR on write."""

    __tablename__ = "expenses"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_expenses_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    description: Mapped[str] = mapped_column(String(255))
    category: Mapped[str] = mapped_column(String(64))
    submitted_by: Mapped[str] = mapped_column(String(255))
    original_amount_minor: Mapped[int]
    original_currency: Mapped[str] = mapped_column(String(3))
    converted_amount_minor: Mapped[int]
    fx_rate: Mapped[Decimal] = mapped_column(Numeric(18, 8))
    status: Mapped[str] = mapped_column(String(8), default="pending", index=True)
    submitted_at: Mapped[datetime] = mapped_column(
        default=lambda: datetime.now(timezone.utc)
    )
    decided_at: Mapped[datetime | None] = mapped_column(default=None)
