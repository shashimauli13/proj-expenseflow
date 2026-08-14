"""Pydantic v2 request and response models for expenses."""

from datetime import datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ExpenseStatus(str, Enum):
    """Lifecycle states for an expense."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class ExpenseCreate(BaseModel):
    """Payload for submitting a new expense."""

    description: str = Field(min_length=1, max_length=255)
    amount_minor: int = Field(gt=0, description="Amount in integer minor units (e.g. paise)")
    currency: str = Field(min_length=3, max_length=3, description="ISO 4217 currency code")
    category: str = Field(min_length=1, max_length=64)
    submitted_by: str = Field(min_length=1, max_length=255)

    @field_validator("currency")
    @classmethod
    def currency_must_be_alpha(cls, value: str) -> str:
        """Reject codes that aren't 3 letters (e.g. digits or symbols)."""
        if not value.isalpha():
            raise ValueError("currency must be a 3-letter alphabetic code")
        return value.upper()


class ExpenseRead(BaseModel):
    """An expense as returned by the API, including its base-currency amount and status."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    description: str
    category: str
    submitted_by: str
    original_amount_minor: int
    original_currency: str
    converted_amount_minor: int
    fx_rate: Decimal
    status: ExpenseStatus
    submitted_at: datetime
    decided_at: datetime | None
