# ExpenseFlow Architecture

## Scope

CLAUDE.md's brief: a single journey — submit an expense, convert it to base
currency (INR), approve or reject it. This document is the agreed target
architecture for that journey. Two scope decisions anchor everything below:

1. **No categories table.** The existing scaffold's Category CRUD and
   summary-by-category endpoint are out of scope — the brief only calls for
   expenses, and CLAUDE.md forbids inventing endpoints outside the brief.
   (`category` as a plain string *field* on `Expense` is a separate decision,
   see point 3.)
2. **Amount input is integer minor units + ISO currency code** (e.g. `450`
   paise + `"USD"`), not decimal major units — CLAUDE.md's "money is stored
   as integer minor units, never float" rule is applied at the wire boundary
   too, not just in storage. The server performs the FX lookup and converts
   to INR minor units at submission time.
3. **`category` and `submitted_by` are in scope** (updated 2026-08-12,
   superseding the original "deliberately not included" decision below).
   Both are plain required string fields — no `categories` table, no auth,
   no FK, just free-text columns on `Expense`.

---

## 1. Schema — `expenses` table

Single table, no `categories` table.

| Column | Type | Reason |
|---|---|---|
| `id` | `Integer`, PK | Identifier used in path params (`/expenses/{id}`, `.../approve`). |
| `description` | `String(255)`, not null | What the expense is — the record isn't auditable without it. |
| `category` | `String(64)`, not null | Free-text grouping for the expense. No `categories` table or FK (added 2026-08-12, see Scope point 3). |
| `submitted_by` | `String(255)`, not null | Free-text submitter identifier. No auth/user table (added 2026-08-12, see Scope point 3). |
| `original_amount_minor` | `Integer`, not null | Amount as submitted, in minor units of `original_currency`. Audit trail of exactly what was typed, independent of FX. |
| `original_currency` | `String(3)`, not null | ISO 4217 code needed to interpret `original_amount_minor` and to know which FX pair was queried. |
| `converted_amount_minor` | `Integer`, not null | INR-normalized amount in paise — the canonical base-currency figure the brief requires; approve/reject acts on this. |
| `fx_rate` | `Numeric(18, 8)`, not null | Exact rate (origin→INR) used at submission time, as `Decimal`. Lets you reconstruct *why* `converted_amount_minor` is what it is, even after live rates move. Not a float — this is an audit field, and float would reintroduce the exact imprecision the money columns are designed to avoid. |
| `status` | `String(8)`, not null, default `"pending"`, indexed, `CHECK (status IN ('pending','approved','rejected'))` | Explicit state machine. Indexed because "list pending" is the main operational query. |
| `submitted_at` | `DateTime`, not null, default now (UTC) | Anchors the audit trail; the "as of" time for `fx_rate`. |
| `decided_at` | `DateTime`, nullable | Set on approve/reject; `NULL` while pending. Cheap "has this been decided" check. |

**Why integer minor units, never float:** binary floats can't represent most
decimal fractions exactly, so repeated arithmetic/comparison on float money
drifts silently. Both amount columns are `Integer` minor units for this
reason — including `original_amount_minor`, since storing the origin amount
as float would just relocate the bug rather than remove it.

**Superseded 2026-08-12:** this section previously excluded `submitted_by`
as out of scope ("the brief has no auth concept"). That's no longer the
decision — `submitted_by` is now a plain string column, not a user/auth
reference (no FK, no login, no identity verification). `approved_by` remains
out of scope; the brief has no reviewer-identity concept.

```python
class Expense(Base):
    __tablename__ = "expenses"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="ck_expenses_status"),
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
    submitted_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(timezone.utc))
    decided_at: Mapped[datetime | None] = mapped_column(default=None)
```

---

## 2. Endpoints

**Conversion is part of `POST /expenses`, not a separate endpoint.** The
brief describes one journey, not three independent actions, and there's no
reason to persist an unconverted expense — approval decisions need the
base-currency figure. A separate convert step would add a 4th status the
brief never asks for.

| # | Method & path | Request body | Success response | Failure modes |
|---|---|---|---|---|
| 1 | `POST /expenses` | `{description: str, category: str, submitted_by: str, amount_minor: int (>0), currency: str (3-letter ISO)}` | `201` → full expense row incl. `converted_amount_minor`, `fx_rate`, `status="pending"` | `422` invalid input |
| 2 | `GET /expenses` | — (optional `?status=pending\|approved\|rejected` and/or `?category=`) | `200` → list of expenses | `422` invalid status filter |
| 3 | `GET /expenses/{id}` | — | `200` → expense row | `404` not found |
| 4 | `POST /expenses/{id}/approve` | — (empty) | `200` → row with `status="approved"`, `decided_at` set | `404` not found; `409` not currently pending |
| 5 | `POST /expenses/{id}/reject` | — (empty) | `200` → row with `status="rejected"`, `decided_at` set | `404` not found; `409` not currently pending |

**Un-deferred (2026-08-12):** `GET /expenses` is now implemented as a plain
filtered `SELECT`, as anticipated above — no new decisions needed for it.

**FX conversion is currently a passthrough, not a lookup (2026-08-12).**
`POST /expenses` sets `converted_amount_minor = amount_minor` and
`fx_rate = Decimal(1)` unconditionally, with a `# TODO` marking where a real
FX lookup/conversion goes. This supersedes the earlier fixed-rate-dict stub
(§3) — there is currently no `400 Unsupported currency` path at all, since
no currency is looked up against anything. Any 3-letter alphabetic code
passes `ExpenseCreate` validation and is stored as-is.

`approve`/`reject` are `POST` action sub-paths (not `PATCH`) because they're
one-way decisions, not idempotent field replacement — this drives the `409`
semantics in edge case 3 below. The existing `GET /health` is infra, not
brief scope, and stays as-is.

`ExpenseRead` fields: `id, description, category, submitted_by, original_amount_minor, original_currency, converted_amount_minor, fx_rate, status, submitted_at, decided_at`.

---

## 3. File layout

Flat 5-file layout exactly as CLAUDE.md specifies — no `routers/` package.

- **`app/db.py`** (rename of today's `database.py`) — `load_dotenv()`, `DATABASE_URL`, `engine`, `SessionLocal`, `Base`, `get_db()`. Content carries over unchanged, just renamed.
- **`app/models.py`** — the single `Expense` ORM class from §1 (now including `category`/`submitted_by`). `Category` deleted.
- **`app/schemas.py`** — `ExpenseStatus` (`str`/`Enum` — not `StrEnum`, since the target venv is Python 3.10 and `StrEnum` needs 3.11+), `ExpenseCreate`, `ExpenseRead` (pydantic v2, `ConfigDict(from_attributes=True)`, matching existing convention). `Category`/`CategoryTotal` deleted.
- **`app/routes.py`** (replaces `routers/expenses.py`, drops `routers/categories.py`) — one `APIRouter(prefix="/expenses", tags=["expenses"])` with the 5 handlers from §2, typed and docstringed.
- **`app/main.py`** — `FastAPI(title="ExpenseFlow", lifespan=lifespan)`, where `lifespan` calls `app.db.init_db()` on startup (updated 2026-08-12; previously called `Base.metadata.create_all(...)` directly at import time — behaviorally equivalent, just deferred to the FastAPI startup hook), `include_router(routes.router)`, existing `/health`. Note: `tests/conftest.py` overrides the `get_db` dependency but not `app.db.engine` itself, so `init_db()` still runs against the real `expenseflow.db` file during tests (pre-existing gap, not introduced by this change — `*.db` is gitignored so it's harmless, just untidy).
- **FX conversion is currently a straight passthrough in `app/routes.py`** (updated 2026-08-12, superseding the fixed-rate-dict stub described below): `converted_amount_minor = amount_minor`, `fx_rate = Decimal(1)`, with a `# TODO` comment marking where a real lookup goes. No `get_fx_rate` helper exists right now. The stub-helper design directly below, and the real-provider design further down, are both preserved as the intended next steps, in that order.

**Previous stub (superseded 2026-08-12, kept for reference):** FX rate
lookup as a module-level helper in `app/routes.py`. The real-provider
design (real `httpx` call, `FX_API_URL`/`FX_API_KEY`, 400 vs 502 semantics)
is documented as-is below for when it's actually built; the superseded
`get_fx_rate` stub was a fixed-rate dict (`INR`/`USD`/`EUR` → `Decimal`)
with no network call, so it could only ever raise the `400 Unsupported
currency` case — the `502` upstream-failure path never existed. This kept
tests network-free without needing `monkeypatch`.

```python
def get_fx_rate(base_currency: str, quote_currency: str = "INR") -> Decimal:
    """Fetch the exchange rate from base_currency to quote_currency.

    Raises HTTPException(400) for an unsupported currency and
    HTTPException(502) for any upstream failure.
    """
```

Other notes (apply once the real call above replaces the stub):
- Keep handlers sync `def` (matching the existing sync `Session` style) — a sync `httpx.Client()` call inside a sync route is consistent, no need for `async def`/`AsyncSession` elsewhere.
- New env vars: `FX_API_URL` (and `FX_API_KEY` if the chosen provider needs one), read via `os.getenv` in `routes.py`. Add both to `.env.example`. No new dependency — `httpx` is already in `requirements.txt`.
- Tests stub the FX call via `monkeypatch.setattr(routes, "get_fx_rate", fake_rate_fn)` rather than mocking `httpx` directly, since no HTTP-mocking library is in the approved dependency list — consistent with how `tests/conftest.py` already overrides `get_db`.

---

## 4. Edge-case decisions

**1. Rounding an FX rate against integer minor units.** A rate like
`91.234567` times an integer minor-unit count is only exact in `Decimal`,
never binary `float`. `ExpenseCreate.amount_minor` is typed `int` (updated
2026-08-12 — the wire input is already minor units, not a `Decimal` major
amount; see Scope point 2), so `float` never enters the amount side of the
pipeline at all. `fx_rate` is still `Decimal` (from the stubbed rate table
today, from a real provider later), so the multiplication still needs care:
do it in one pure function, `convert_to_inr_minor(amount_minor: int, rate: Decimal) -> int`,
using `(Decimal(amount_minor) * rate).quantize(Decimal("1"), rounding=ROUND_HALF_UP)`
— one documented rounding rule, unit-testable without a network call.
`fx_rate` is persisted at `Numeric(18,8)` so the exact rate behind any
conversion is always recoverable.

**2. FX API slow, down, rate-limited, or given an unsupported currency.**
Two failure classes get different HTTP semantics: a well-formed but
unrecognized currency code is `400` (`"Unsupported currency: XYZ"`); a
timeout/connection error/5xx/429 is `502` (`"Currency conversion service
unavailable, try again"`). **Not yet applicable (2026-08-12):** today's
`get_fx_rate` is a fixed-rate dict lookup with no network call, so only the
`400` path is reachable — there's no upstream to time out or rate-limit
yet. The `502` semantics below apply once the stub is replaced with a real
`httpx.Client(timeout=5.0)` call, no automatic retry — a fast clear failure
beats hidden retry latency for a PoC. Order handler logic as validate →
call FX → convert/round → insert → commit → `201`, so the DB insert only
happens after both the FX call and conversion succeed — no half-written row
with a null `converted_amount_minor`, and a failed submission is always
safe to retry as a whole `POST /expenses` call.

**3. Concurrent or repeated approve/reject on the same expense.** Two
requests for the same id (approve+approve, or approve+reject) can genuinely
interleave across FastAPI's threadpool. A naive select-then-update has a
TOCTOU race. Use a single conditional `UPDATE` as compare-and-swap:
`UPDATE expenses SET status='approved', decided_at=:now WHERE id=:id AND status='pending'`
via SQLAlchemy Core, then check `result.rowcount`. `rowcount == 1` → commit
and return `200`. `rowcount == 0` → ambiguous, so follow up with
`db.get(Expense, id)`: `None` → `404`; otherwise → `409`
(`"Expense is already {status}"`). SQLite serializes writers at the file
level, so this is race-safe without extra locking, and it also makes
accidental double-clicks or client retries idempotent against
double-processing.
