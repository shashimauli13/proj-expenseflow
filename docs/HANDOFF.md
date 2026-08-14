# ExpenseFlow — Handoff

## What it does

ExpenseFlow is a small FastAPI service covering one user journey: submit an expense,
normalise it to a base currency (INR), and approve or reject it. It's a proof of concept,
not a production system — see `CLAUDE.md` and `docs/ARCHITECTURE.md` for the brief and the
design decisions behind it.

There are two processes in this repo:

- **The API** (`app/`) — the actual service. FastAPI + SQLAlchemy on SQLite.
- **An optional Streamlit UI** (`ui/app.py`) — a thin front end that calls the API over
  HTTP. Not required for the API to function; nothing in `app/` depends on it.

## How it works

### Request flow

1. `POST /expenses/` accepts a description, amount (integer minor units), 3-letter
   currency code, category, and submitter. It writes one `Expense` row with
   `status="pending"`.
2. **FX conversion is currently a passthrough**, not a real lookup: `converted_amount_minor`
   is set equal to the submitted `amount_minor`, and `fx_rate` is hardcoded to `1`,
   regardless of `currency`. There's a `# TODO` in `app/routes.py:create_expense` marking
   where a real rate lookup/conversion goes. Nothing downstream (approve/reject, insights)
   distinguishes converted vs. original amounts today — they're always equal.
3. `GET /expenses/` and `GET /expenses/{id}` are plain reads, with optional `status` and
   `category` filters on the list endpoint.
4. `POST /expenses/{id}/approve` and `/reject` move a *pending* expense to a terminal
   state. This is implemented as a single conditional `UPDATE ... WHERE status='pending'`
   (see `app/routes.py:_decide`), not a select-then-update, specifically to avoid a
   check-then-act race if two requests hit the same expense concurrently. `rowcount == 1`
   means the transition happened; `rowcount == 0` means it was already decided (→ `409`) or
   doesn't exist (→ `404`).
5. `GET /reports/insights` reads every expense in the table and sends a compact summary
   (amount, category, status per row — no free-text fields) to the Claude API
   (`claude-sonnet-4-6`) asking for three bullet-point insights. Any failure (missing key,
   rate limit, network error, unexpected exception) is caught in `app/insights.py` and
   turned into a fixed fallback string — this endpoint never 5xxs because of the LLM call.

### Data model

Single table, `expenses` (`app/models.py`). No `categories` table, no user/auth table —
`category` and `submitted_by` are free-text string columns, not foreign keys. Money is
always integer minor units (see the ADR at `docs/adr/0001-money-as-integer-minor-units.md`
for why). `status` has a DB-level `CHECK` constraint restricting it to
`pending`/`approved`/`rejected`, in addition to the pydantic enum on the API side.

### Storage

SQLite, single file, path from `DATABASE_URL` (default `sqlite:///./expenseflow.db`).
Tables are created via `Base.metadata.create_all()` in the FastAPI `lifespan` handler on
every startup — there is **no migrations tool** (no Alembic). Schema changes require either
a manual `ALTER TABLE`/rebuild, or deleting the `.db` file in a non-production environment.

## What a deployment engineer needs to know

- **No auth.** Every endpoint is unauthenticated. `submitted_by` is a free-text field the
  client supplies, not a verified identity — don't treat it as one. Do not expose this
  service to the public internet as-is.
- **No CORS configuration.** `app/main.py` doesn't set any `CORSMiddleware`. If a browser
  UI on a different origin needs to call this API, that middleware has to be added.
- **SQLite is a single file, single writer.** `connect_args={"check_same_thread": False}`
  is set for SQLite specifically (`app/db.py`) so multiple FastAPI worker threads can share
  one connection pool, but SQLite still serializes writers at the file level. This does not
  scale horizontally — running multiple instances/processes against the same `.db` file
  works but doesn't get you more write throughput, and it doesn't work at all across
  separate machines/disks. For anything beyond a single-instance PoC deployment, swap
  `DATABASE_URL` for a real server (Postgres, etc.) — the SQLAlchemy layer should port with
  just a connection-string and dependency change, but this hasn't been tested against
  anything but SQLite.
- **Secrets.** Two env vars matter operationally:
  - `DATABASE_URL` — defaults to a local SQLite file if unset.
  - `ANTHROPIC_API_KEY` — required only for `/reports/insights` to return real output;
    every other endpoint works without it. If unset, insights silently falls back to a
    static string rather than erroring, so a missing key won't show up as a failed health
    check or a 5xx — check logs (`logger.exception` calls in `app/insights.py`) if insights
    look wrong.
  - Neither is validated at startup. A bad `DATABASE_URL` fails the first time a request
    touches the DB, not at process boot.
- **No rate limiting, no request size limits, no structured logging/metrics/tracing.** None
  of the standard production middleware is present. If this goes anywhere near real traffic,
  budget for adding it.
- **`/health` is a bare liveness check** (`{"status": "ok"}`) — it doesn't check DB
  connectivity or the Anthropic key. It will return `200` even if the database file is
  unwritable or `ANTHROPIC_API_KEY` is missing/invalid.
- **The Streamlit UI, if deployed, is a separate process** that must be pointed at the API
  via the `API_BASE` env var (default `http://127.0.0.1:8000`). `streamlit` is not in
  `requirements.txt` (it's genuinely optional), so it needs its own install step and its own
  process/port if you're standing it up alongside the API.
- **Money is always integer minor units**, on the wire and in storage — never a float. See
  the ADR for the full rationale; the short version is: don't "fix" a `Decimal`/`int` field
  by converting it to `float` anywhere in this codebase.
- **Tests don't touch the real DB file** for expense data (they use an in-memory SQLite +
  `get_db` override), but `init_db()` still runs against the real `expenseflow.db` on
  startup during tests too (a pre-existing, harmless gap noted in
  `docs/ARCHITECTURE.md` — the file is gitignored, just untidy). Don't be surprised to see
  `expenseflow.db` created/touched by a local test run.
