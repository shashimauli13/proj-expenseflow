"""Expense submission, retrieval, and approval/rejection endpoints."""

from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db import get_db
from app.insights import generate_insight
from app.models import Expense
from app.schemas import ExpenseCreate, ExpenseRead, ExpenseStatus

router = APIRouter(prefix="/expenses", tags=["expenses"])
reports_router = APIRouter(prefix="/reports", tags=["reports"])


@router.post("/", response_model=ExpenseRead, status_code=201)
def create_expense(expense: ExpenseCreate, db: Session = Depends(get_db)) -> Expense:
    """Submit a new expense with status "pending"."""
    # TODO: replace this passthrough with a real FX lookup/conversion to INR.
    converted_amount_minor = expense.amount_minor
    fx_rate = Decimal(1)

    db_expense = Expense(
        description=expense.description,
        category=expense.category,
        submitted_by=expense.submitted_by,
        original_amount_minor=expense.amount_minor,
        original_currency=expense.currency,
        converted_amount_minor=converted_amount_minor,
        fx_rate=fx_rate,
    )
    db.add(db_expense)
    db.commit()
    db.refresh(db_expense)
    return db_expense


@router.get("/", response_model=list[ExpenseRead])
def list_expenses(
    status: ExpenseStatus | None = None,
    category: str | None = None,
    db: Session = Depends(get_db),
) -> list[Expense]:
    """List expenses, optionally filtered by status and/or category."""
    query = select(Expense)
    if status is not None:
        query = query.where(Expense.status == status.value)
    if category is not None:
        query = query.where(Expense.category == category)
    return list(db.scalars(query).all())


@router.get("/{expense_id}", response_model=ExpenseRead)
def get_expense(expense_id: int, db: Session = Depends(get_db)) -> Expense:
    """Fetch a single expense by id."""
    expense = db.get(Expense, expense_id)
    if expense is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    return expense


def _decide(db: Session, expense_id: int, target_status: ExpenseStatus) -> Expense:
    """Move a pending expense to approved/rejected via compare-and-swap update."""
    result = db.execute(
        update(Expense)
        .where(Expense.id == expense_id, Expense.status == ExpenseStatus.PENDING.value)
        .values(status=target_status.value, decided_at=datetime.now(timezone.utc))
    )
    db.commit()
    if result.rowcount == 1:
        return db.get(Expense, expense_id)

    expense = db.get(Expense, expense_id)
    if expense is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    raise HTTPException(status_code=409, detail=f"Expense is already {expense.status}")


@router.post("/{expense_id}/approve", response_model=ExpenseRead)
def approve_expense(expense_id: int, db: Session = Depends(get_db)) -> Expense:
    """Approve a pending expense."""
    return _decide(db, expense_id, ExpenseStatus.APPROVED)


@router.post("/{expense_id}/reject", response_model=ExpenseRead)
def reject_expense(expense_id: int, db: Session = Depends(get_db)) -> Expense:
    """Reject a pending expense."""
    return _decide(db, expense_id, ExpenseStatus.REJECTED)


@reports_router.get("/insights")
def get_insights(db: Session = Depends(get_db)) -> dict[str, str]:
    """Generate short natural-language spending insights across all expenses."""
    expenses = list(db.scalars(select(Expense)).all())
    expense_dicts = [
        {
            "amount_base_minor": expense.converted_amount_minor,
            "category": expense.category,
            "status": expense.status,
        }
        for expense in expenses
    ]
    insight = generate_insight(expense_dicts)
    return {"insight": insight}
