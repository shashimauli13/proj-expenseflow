# Production readiness gap audit

ExpenseFlow is a proof of concept (see `CLAUDE.md`). This audits the current codebase
(`app/`, `ui/`, `tests/`) against a production bar, area by area. Each item states the gap
as it exists today, whether it's **blocking** (must fix before any real, non-trusted-network
deployment) or **deferrable** (acceptable to defer, with a stated trigger for when it stops
being deferrable), and a rough effort estimate. Effort estimates are dev-days for one
engineer familiar with the codebase, not calendar time.

## Summary table

| Area | Classification | Rough effort |
|---|---|---|
| Authentication and key rotation | Blocking | 2–4 days (API key) / 1–2 weeks (OAuth2/OIDC) |
| Input validation | Deferrable today, blocking once FX is real | 0.5–2 days |
| Rate limiting | Blocking for `/reports/insights`, deferrable elsewhere | 1–4 days |
| Observability and logging | Blocking | 2–3 days (logging) + ~1 week (metrics/tracing) |
| Error handling | Deferrable, but low effort — worth doing early | 1–2 days |
| DB migrations and pooling | Blocking (before schema changes / non-SQLite DB) | 1.5–3 days |
| Secrets management | Blocking | 15 min (fix `.env.example`) + 2–3 days (real secrets manager) |
| Tests and coverage | Blocking (insights + concurrency), deferrable (tooling) | 2–2.5 days |
| Deployment and health checks | Blocking | 3.5–4.5 days |
| Data privacy for expense data | Blocking (before real data) | 3–4 days (after auth exists) |

---

## 1. Authentication and key rotation

**Gap.** Every endpoint (`/expenses/*`, `/reports/insights`, `/health`) is fully
unauthenticated — no API key, session, or token of any kind. Anyone with network access can
submit, list, read, approve, or reject any expense. `submitted_by` is a free-text field the
client supplies and is never verified — it identifies nothing.

The one real secret in the system, `ANTHROPIC_API_KEY`, is read via `os.environ.get()`
inside `generate_insight()` on every call (`app/insights.py`), so there's no in-process
caching to invalidate, but there's also no rotation mechanism at all: rotating the key means
changing the environment and restarting the process, with no overlap window, no versioning,
and no way to detect or alert on an expired/revoked key beyond the generic
`anthropic.APIStatusError` fallback path.

**Classification: Blocking.** Auth is a baseline requirement for any service handling even
pseudo-financial records outside a fully trusted, network-isolated environment.

**Effort.** A minimal API-key header check (single shared secret or per-caller keys, checked
in a FastAPI dependency) is ~2–4 days including tests. Real user-level auth (OAuth2/OIDC
against an identity provider, plus role separation between "submitter" and "approver") is
~1–2 weeks. Key rotation for `ANTHROPIC_API_KEY` specifically — moving it into a secrets
manager with automatic rotation — is covered under Secrets management (§7) below rather than
duplicated here.

## 2. Input validation

**Gap.** `pydantic` enforces shape (string lengths, `amount_minor > 0`, `currency` is
3 alphabetic characters uppercased) but not semantics:
- `currency` isn't checked against an actual ISO 4217 list — `"ZZZ"` passes validation just
  as `"USD"` does. Harmless today because FX conversion is a passthrough (see
  `docs/ARCHITECTURE.md`), but once a real FX lookup lands, an unvalidated currency either
  needs to be rejected at the API boundary or handled as a lookup-miss — right now there's no
  boundary check to build that on top of.
- `category` and `submitted_by` are unconstrained free text — no allow-list, no
  sanitization. Not an injection risk today (SQLAlchemy parameterizes everything, and the
  only current consumer, the Streamlit UI, renders via `st.dataframe`, which doesn't
  interpret HTML), but that safety is incidental to how the data happens to be displayed
  today, not an enforced guarantee.
- No request body size limit is configured (Starlette/Uvicorn defaults apply).

**Classification: Deferrable today**, since the passthrough FX and safe rendering paths mean
nothing currently breaks. **Becomes blocking** the moment a real FX lookup or any new
HTML-rendering consumer of `description`/`category` is added.

**Effort.** ISO 4217 validation via a static code list or a small library: ~0.5 day. General
hardening (body size limits, stricter field constraints): ~1–2 days.

## 3. Rate limiting

**Gap.** No rate limiting exists anywhere in the stack (no `slowapi`, no
`starlette`-level throttling, and nothing assumed at a reverse proxy since none is
documented). Every endpoint can be called at unlimited frequency by any caller.
`GET /reports/insights` is the sharpest edge here: it does a full table scan
(`select(Expense)` with no limit) and makes one paid Claude API call per request — unlimited
calls to this endpoint translate directly into unbounded third-party spend and is a
straightforward way to run up a bill or exhaust a rate-limited API key, independent of any
classic DoS concern.

**Classification: Blocking for `/reports/insights`** before any deployment reachable by
untrusted or high-volume traffic — cost exposure, not just availability, is at stake.
**Deferrable for the CRUD endpoints** in a trusted-network-only deployment, but should not
stay deferred once the service is reachable by anyone outside the team.

**Effort.** Basic per-IP/per-key limiting via `slowapi` or equivalent middleware, applied at
least to `/reports/insights`: ~1 day. Broader, tiered limiting across all endpoints:
~3–4 days.

## 4. Observability and logging

**Gap.** There is no structured logging framework, no request/access logging beyond
Uvicorn's own default output, no request ID or correlation ID propagation, no metrics
(Prometheus/StatsD/etc.), and no tracing (OpenTelemetry or similar). The only logging calls
in the codebase are the `logger.exception`/`logger.error` calls inside
`app/insights.py`'s exception handlers, using an unconfigured stdlib logger — with no handler
or formatter set up anywhere in `app/`, those calls fall back to Python's default "handler of
last resort," which prints unstructured text to stderr and isn't wired to go anywhere
durable. There is no visibility into approve/reject decisions beyond the `decided_at`
timestamp in the DB, and no audit trail of who called what.

**Classification: Blocking.** Operating any service with no metrics, no tracing, and only
incidental exception logging means outages and abuse are invisible until a user reports them.

**Effort.** Structured logging (stdlib `logging.config` + JSON formatter, or `structlog`)
plus a request-ID middleware: ~2–3 days. Metrics and tracing (OpenTelemetry SDK, instrumented
via `fastapi`/`sqlalchemy` integrations): ~1 week.

## 5. Error handling

**Gap.** The app relies entirely on FastAPI's default exception handling. `app/insights.py`
has genuinely good, specific handling of Anthropic SDK failure modes (`NotFoundError`,
`RateLimitError`, `APIConnectionError`, `APIStatusError`, plus a catch-all) with a safe
fallback — that's the one place error handling is deliberate. Everywhere else (DB errors,
unexpected exceptions in the `/expenses` routes) has no custom exception handler, so any
unhandled error becomes FastAPI's generic 500 with no consistent error envelope, and no
distinction is made between "expected client error we chose not to model" and "genuine bug."
FastAPI doesn't leak stack traces into the response body by default, so the client-facing
risk is lower than it might sound, but there's still no uniform error contract for API
consumers to code against.

**Classification: Deferrable**, but cheap enough that it's worth doing well before it becomes
urgent — the current gap won't cause an incident, but a first real 500 in production will be
harder to debug and harder for a client to handle gracefully without one.

**Effort.** Global exception handler(s) producing a consistent error envelope (e.g.
`{"detail": ..., "error_code": ...}`) plus explicit handling of common DB errors
(`IntegrityError`, connection loss): ~1–2 days.

## 6. Database migrations and pooling

**Gap.** Schema is managed entirely by `Base.metadata.create_all()`, called on every
startup from the FastAPI `lifespan` handler (`app/main.py` → `app/db.py:init_db`). This only
creates missing tables — it never alters existing ones. There is no Alembic (or any
migration tool) in the repo, so any real schema change (new column, changed constraint, new
index) has no safe, repeatable upgrade path against a running database with data in it.
Separately, `create_engine()` in `app/db.py` uses SQLAlchemy's defaults with no
`pool_size`/`max_overflow`/`pool_timeout`/`pool_pre_ping` tuning — irrelevant for SQLite's
single-writer model today, but a real gap the moment `DATABASE_URL` points at Postgres or
similar under concurrent load.

**Classification: Blocking** — specifically, blocking before (a) any schema change ships
against a database with real data in it, and (b) any move off SQLite to a server-based DB.

**Effort.** Introduce Alembic with a baseline migration matching the current schema:
~1–2 days. Pooling configuration and load-testing for the target production DB: ~0.5–1 day.

## 7. Secrets management

**Gap.** Both configured secrets (`DATABASE_URL`, `ANTHROPIC_API_KEY`) are read from a local
`.env` file via `python-dotenv` — a reasonable local-dev pattern, not an acceptable
production one: no encryption at rest, no access control on who can read the file, no audit
trail, and no rotation support (see §1). Separately, and independent of the production-vs-dev
question, `.env.example` in this repo currently documents only `DATABASE_URL` — it omits
`ANTHROPIC_API_KEY` entirely, so anyone provisioning a new environment from the example file
alone will get a working service where `/reports/insights` silently and permanently returns
the fallback string, with nothing in the setup flow telling them why.

**Classification: Blocking** for the plaintext-`.env`-in-production pattern. The
`.env.example` omission is a smaller, independent documentation gap worth fixing regardless
of the larger secrets-manager work.

**Effort.** Fixing `.env.example` to document `ANTHROPIC_API_KEY`: ~15 minutes. Migrating to
a real secrets manager (AWS Secrets Manager, Vault, etc.) and wiring it into app startup in
place of `load_dotenv()`: ~2–3 days.

## 8. Tests and coverage

**Gap.** `tests/test_expenses.py` covers the five `/expenses` endpoints reasonably well:
happy path, `422` validation failures, `404`, and the `409` already-decided case. Outside
that file, there is **zero test coverage** for:
- `GET /health`.
- `GET /reports/insights` and all of `app/insights.py` — no test exercises the Anthropic
  call, the fallback path, or any of the five specific exception branches.
- Concurrent approve/reject behavior — the compare-and-swap `UPDATE` in `_decide()` exists
  specifically to be race-safe under concurrent requests, but no test actually issues
  concurrent requests against the same expense to verify that.

There's also no coverage tooling installed (`pytest-cov` is absent), so actual line/branch
coverage is unmeasured rather than known-high, and no contract/OpenAPI-schema tests or
load/perf tests exist.

**Classification: Blocking** for `app/insights.py` (an entire external-API integration
shipping with no tests at all, including no test of its own fallback behavior) and for the
concurrency test (the documented reason the CAS design exists is currently unverified).
**Deferrable** for coverage tooling and perf/load tests.

**Effort.** Tests for `app/insights.py` (mocking the `anthropic.Anthropic` client, covering
success and each exception branch): ~1 day. A concurrency test for approve/reject (e.g.
threaded or async concurrent calls against the same expense id, asserting exactly one
`200` and the rest `409`): ~0.5–1 day. Adding `pytest-cov` and a CI coverage gate:
~0.5 day.

## 9. Deployment and health checks

**Gap.** There is no `Dockerfile`, no process-manager config, and no CI/CD pipeline anywhere
in the repo — the only documented way to run this is `python -m uvicorn app.main:app
--reload`, which is a development flag (auto-reload, single process). There's no documented
production equivalent (worker count, `gunicorn` + Uvicorn workers, or similar). `GET /health`
is a bare liveness check — it returns `{"status": "ok"}` unconditionally and never touches the
database or the Anthropic key, so it can't detect "the DB file is unwritable" or "the
Anthropic key is invalid" as a readiness failure. There's no graceful-shutdown handling
beyond whatever Uvicorn does by default, and no documented rollback procedure.

**Classification: Blocking** — there is currently no repeatable, automatable way to deploy
this service at all beyond a manual command on a single machine.

**Effort.** `Dockerfile` plus a production process config (Uvicorn workers or
Uvicorn-behind-Gunicorn, no `--reload`): ~1 day. A real readiness probe (e.g. a DB ping,
separate from the existing liveness `/health`): ~0.5 day. A CI pipeline (test → build →
deploy), scope depending on the target platform: ~2–3 days.

## 10. Data privacy for expense data

**Gap.** `description` and `submitted_by` are unconstrained free-text fields that can contain
PII (names, and whatever else a submitter types into a description). There is no data
classification, no encryption at rest (the SQLite file is plaintext on disk, and any
future Postgres instance would need this configured explicitly), no access control on who
can read any expense (see §1 — this is the sharpest consequence of having no auth at all:
every expense, including the `submitted_by` field, is readable by anyone who can reach the
API), and no data retention or deletion policy — rows persist indefinitely with no
soft-delete, anonymization, or archival path.

One thing is already done right and worth preserving deliberately: `GET /reports/insights`
(`app/routes.py:get_insights`) builds its payload to the Anthropic API from only
`converted_amount_minor`, `category`, and `status` — it does **not** forward `description` or
`submitted_by`. That minimization is currently correct but implicit; if the insights payload
is ever extended, that scoping decision should be revisited explicitly rather than expanded
by accident.

**Classification: Blocking** before any real (non-synthetic/non-test) expense data is stored
in this system, given there is currently no access control of any kind gating who can read
it.

**Effort.** Access control sufficient to gate read access to expense data depends entirely on
the auth work in §1 (no separate estimate — it's the same work). At-rest encryption (moving
to an encrypted disk/DB, e.g. an encrypted Postgres instance) once auth exists: ~2–3 days.
A retention/deletion policy is primarily a product decision; implementation once decided
(soft-delete or scheduled purge): ~1 day.
