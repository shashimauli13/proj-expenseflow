"""Streamlit UI for the ExpenseFlow API: submit expenses, list them, and generate spending insights."""

import os

import httpx
import streamlit as st

API_BASE = os.environ.get("API_BASE", "http://127.0.0.1:8000")


def _get(path: str, timeout: float = 10.0) -> httpx.Response | None:
    """GET a path under API_BASE, showing a friendly error instead of a stack trace."""
    try:
        response = httpx.get(f"{API_BASE}{path}", timeout=timeout)
        response.raise_for_status()
        return response
    except httpx.RequestError:
        st.error(f"Could not reach the ExpenseFlow API at {API_BASE}. Is it running?")
    except httpx.HTTPStatusError as exc:
        st.error(f"API returned an error ({exc.response.status_code}): {exc.response.text}")
    return None


def _post(path: str, payload: dict, *, silent: bool = False) -> httpx.Response | None:
    """POST a path under API_BASE, showing a friendly error instead of a stack trace."""
    try:
        response = httpx.post(f"{API_BASE}{path}", json=payload, timeout=10.0)
        response.raise_for_status()
        return response
    except httpx.RequestError:
        if not silent:
            st.error(f"Could not reach the ExpenseFlow API at {API_BASE}. Is it running?")
    except httpx.HTTPStatusError as exc:
        if not silent:
            st.error(f"API returned an error ({exc.response.status_code}): {exc.response.text}")
    return None


def _format_minor(amount_minor: int) -> str:
    """Format integer minor units (paise/cents) as a two-decimal major-unit string."""
    return f"{amount_minor / 100:,.2f}"


def _to_display_row(expense: dict) -> dict:
    """Build a table row with amounts converted to major units and status capitalized."""
    return {
        "id": expense["id"],
        "description": expense["description"],
        "category": expense["category"],
        "submitted_by": expense["submitted_by"],
        "original_amount": f"{_format_minor(expense['original_amount_minor'])} {expense['original_currency']}",
        "amount_inr": f"₹{_format_minor(expense['converted_amount_minor'])}",
        "status": expense["status"].capitalize(),
        "submitted_at": expense["submitted_at"],
        "decided_at": expense["decided_at"],
    }


st.set_page_config(page_title="ExpenseFlow")
st.title("ExpenseFlow")
st.caption("Submit expenses, review them, and generate spending insights.")

if "submitting" not in st.session_state:
    st.session_state.submitting = False
if "pending_payload" not in st.session_state:
    st.session_state.pending_payload = None
if "flash" not in st.session_state:
    st.session_state.flash = None

st.header("Submit an expense")
with st.form("submit_expense", clear_on_submit=True):
    description = st.text_input("Description")
    amount = st.number_input("Amount", min_value=0.01, step=0.01, format="%.2f")
    currency = st.text_input("Currency", value="INR", max_chars=3)
    category = st.text_input("Category")
    submitted_by = st.text_input("Submitted by")
    submit_clicked = st.form_submit_button(
        "Submit expense", disabled=st.session_state.submitting
    )

if submit_clicked and not st.session_state.submitting:
    st.session_state.pending_payload = {
        "description": description,
        "amount_minor": int(round(amount * 100)),
        "currency": currency,
        "category": category,
        "submitted_by": submitted_by,
    }
    st.session_state.submitting = True
    st.rerun()

if st.session_state.submitting:
    response = _post("/expenses/", st.session_state.pending_payload, silent=True)
    if response is not None:
        st.session_state.flash = ("success", "Expense submitted.")
    else:
        st.session_state.flash = (
            "error",
            f"Could not submit the expense. Check that the API at {API_BASE} is reachable and the fields are valid.",
        )
    st.session_state.submitting = False
    st.session_state.pending_payload = None
    st.rerun()

if st.session_state.flash:
    kind, message = st.session_state.flash
    (st.success if kind == "success" else st.error)(message)
    st.session_state.flash = None

st.header("Expenses")
expenses_response = _get("/expenses/")
if expenses_response is not None:
    expenses = expenses_response.json()
    if expenses:
        st.dataframe([_to_display_row(expense) for expense in expenses])
    else:
        st.write("No expenses yet.")

st.header("Insights")
if st.button("Generate insights"):
    insights_response = _get("/reports/insights")
    if insights_response is not None:
        st.markdown(insights_response.json().get("insight", ""))
