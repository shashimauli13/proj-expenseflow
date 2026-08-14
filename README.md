# ExpenseFlow

A small expense submission and approval API. This is a proof of concept, not a production
service. It covers one user journey: submit an expense, normalise it to a base currency
(INR), and approve or reject it.

## Stack

- Python 3.10 (the checked-in `.venv` is built against 3.10; see `docs/ARCHITECTURE.md`)
- FastAPI + Uvicorn
- SQLAlchemy ORM on SQLite (`expenseflow.db`)
- pydantic v2 for request/response models
- httpx (reserved for an external FX rate call — not wired up yet, see below)
- anthropic SDK, used by the `/reports/insights` endpoint
- pytest for tests
- Streamlit, for the optional UI in `ui/app.py` (not declared in `requirements.txt` — see
  [Optional: Streamlit UI](#optional-streamlit-ui))

Money is always stored and passed over the wire as integer minor units (paise/cents),
never as a float.

## Project layout

```
app/
  main.py       FastAPI app, lifespan startup, GET /health
  db.py         engine, session factory, get_db() dependency, init_db()
  models.py     SQLAlchemy Expense model
  schemas.py    pydantic request/response models
  routes.py     /expenses and /reports routers
  insights.py   Claude-powered spending insights helper
ui/
  app.py        optional Streamlit front end
tests/
  test_expenses.py
  conftest.py
```

## Setup on Windows

These steps assume PowerShell or `cmd.exe`, Python 3.10+ on `PATH`, and that you're in the
project root (the folder with `requirements.txt`).

```powershell
# create the virtual environment
python -m venv .venv

# activate it (PowerShell)
.venv\Scripts\Activate.ps1

# activate it (cmd.exe) — use this line instead if you're not in PowerShell
.venv\Scripts\activate.bat

# install dependencies
pip install -r requirements.txt
```

If PowerShell blocks the activation script with an execution-policy error, run:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
```

then re-run `.venv\Scripts\Activate.ps1`.

## Configure .env

Copy the example file and fill it in:

```powershell
copy .env.example .env
```

`app/db.py` reads `DATABASE_URL` via `python-dotenv`:

| Variable | Required | Default | Notes |
|---|---|---|---|
| `DATABASE_URL` | No | `sqlite:///./expenseflow.db` | SQLAlchemy connection string. |
| `ANTHROPIC_API_KEY` | Only for `/reports/insights` | none | Read by `app/insights.py`. Not currently listed in `.env.example` — add it yourself if you want the insights endpoint to return real output instead of the fallback message. |

Never commit a real `.env` file — it's already excluded via `.gitignore`.

## Run the server

```powershell
python -m uvicorn app.main:app --reload
```

The app creates its SQLite tables on startup (`init_db()` in the FastAPI `lifespan`
handler). Interactive docs are available at `http://127.0.0.1:8000/docs` once it's running.

## Run the tests

```powershell
python -m pytest -q
```

Tests run against an in-memory SQLite database (see `tests/conftest.py`) and override the
`get_db` dependency, so they don't touch `expenseflow.db`.

## Optional: Streamlit UI

`ui/app.py` is a small Streamlit front end that submits expenses, lists them, and calls the
insights endpoint. It is not part of the FastAPI app and `streamlit` is not in
`requirements.txt`, so install it separately:

```powershell
pip install streamlit
```

Then, with the API running in one terminal, start the UI in another:

```powershell
streamlit run ui/app.py
```

It talks to the API at `http://127.0.0.1:8000` by default; override with the `API_BASE`
environment variable if the API runs elsewhere.

## Endpoint reference

### `GET /health`

Liveness check.

**Response `200`**
```json
{ "status": "ok" }
```

### `POST /expenses/`

Submit a new expense. Created with `status: "pending"`.

**Request body**

| Field | Type | Constraints |
|---|---|---|
| `description` | string | 1–255 chars |
| `amount_minor` | integer | > 0, integer minor units (e.g. paise/cents) |
| `currency` | string | exactly 3 alphabetic characters; normalised to uppercase (e.g. `"usd"` → `"USD"`) |
| `category` | string | 1–64 chars |
| `submitted_by` | string | 1–255 chars |

```json
{
  "description": "Coffee",
  "amount_minor": 450,
  "currency": "usd",
  "category": "Food",
  "submitted_by": "alice"
}
```

**Response `201`** — the created expense (see [Expense object](#expense-object) below).

> **Note:** FX conversion is currently a passthrough. `converted_amount_minor` is set equal
> to `amount_minor` and `fx_rate` is always `1`, regardless of `currency`. A real FX
> lookup/conversion to INR is not wired up yet (`app/routes.py` has a `TODO` marking where
> it goes).

**Errors:** `422` — validation failure (e.g. `amount_minor <= 0`, malformed currency code).

### `GET /expenses/`

List expenses, optionally filtered.

**Query parameters**

| Param | Type | Notes |
|---|---|---|
| `status` | `pending` \| `approved` \| `rejected` | optional |
| `category` | string | optional, exact match |

**Response `200`** — array of [Expense objects](#expense-object).

### `GET /expenses/{expense_id}`

Fetch a single expense by id.

**Response `200`** — an [Expense object](#expense-object).

**Errors:** `404` — no expense with that id.

### `POST /expenses/{expense_id}/approve`

Approve a pending expense. Sets `status: "approved"` and `decided_at` to the current UTC
time.

**Response `200`** — the updated [Expense object](#expense-object).

**Errors:**
- `404` — no expense with that id.
- `409` — the expense is not currently pending (already approved or rejected).

### `POST /expenses/{expense_id}/reject`

Reject a pending expense. Sets `status: "rejected"` and `decided_at` to the current UTC
time. Same semantics and error codes as `approve` above.

### `GET /reports/insights`

Generate three short natural-language bullet-point insights across all expenses, using the
Claude API (model `claude-sonnet-4-6`).

**Response `200`**
```json
{ "insight": "- ...\n- ...\n- ..." }
```

If the Claude API call fails for any reason (missing/invalid `ANTHROPIC_API_KEY`, rate
limit, network error, unexpected error), the endpoint still returns `200` with a fixed
fallback string instead of raising:

```json
{ "insight": "Insights are currently unavailable. Please try again later." }
```

### Expense object

Returned by the create/list/get/approve/reject endpoints:

| Field | Type | Notes |
|---|---|---|
| `id` | integer | |
| `description` | string | |
| `category` | string | |
| `submitted_by` | string | |
| `original_amount_minor` | integer | amount as submitted, in minor units of `original_currency` |
| `original_currency` | string | ISO 4217 code, uppercase |
| `converted_amount_minor` | integer | base-currency (INR) amount in minor units — currently always equal to `original_amount_minor`, see the passthrough note above |
| `fx_rate` | string (decimal) | rate used at submission time — currently always `"1"` |
| `status` | `pending` \| `approved` \| `rejected` | |
| `submitted_at` | datetime (UTC, ISO 8601) | |
| `decided_at` | datetime (UTC, ISO 8601) \| `null` | `null` while pending |
