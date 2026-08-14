# 1. Money as integer minor units

## Status

Accepted.

## Context

`Expense` needs to store and transmit monetary amounts: the amount as submitted
(`original_amount_minor`, in `original_currency`) and the amount normalised to the base
currency, INR (`converted_amount_minor`). CLAUDE.md's brief states this constraint
directly: "Money is stored as integer minor units (paise / cents), never float." The
question is whether — and where — that rule holds: storage only, or the wire format too.

Binary floating point (`float`/IEEE 754) cannot represent most decimal fractions exactly.
`0.1 + 0.2 != 0.3` in float arithmetic; the error is small per-operation but compounds
under repeated arithmetic and comparison, and it's silent — there's no exception, just a
wrong answer. For money, where amounts are compared for equality (`status` transitions),
summed (future reporting), and multiplied by FX rates, that's not an acceptable failure
mode for a field whose entire job is being exact.

## Decision

Amounts are integers in minor units (e.g. cents, paise) end to end:

- `ExpenseCreate.amount_minor: int` — the wire input is already minor units, not a
  decimal major-unit amount (e.g. `450`, not `4.50`).
- `Expense.original_amount_minor` and `Expense.converted_amount_minor` are `Integer`
  columns.
- `Expense.fx_rate` is the one exception: it's a `Numeric(18, 8)` / `Decimal`, not an
  integer, because a rate is a ratio, not a currency amount — but it is still never
  `float`, for the same exactness reason.
- Any rounding introduced when applying `fx_rate` to `amount_minor` happens in `Decimal`
  arithmetic with an explicit, documented rounding rule
  (`ROUND_HALF_UP`, per `docs/ARCHITECTURE.md` §4), not in float.

The rule is applied at the API boundary, not just at the storage boundary — clients send
and receive minor units, so no float ever enters the pipeline, including on the client
side of the JSON contract.

## Alternatives considered

- **`Decimal`/major-unit amounts on the wire and in storage** (e.g. `4.50`). Rejected:
  `Decimal` is exact but still needs an explicit scale/precision convention, and a
  major-unit representation invites a `float` to sneak in at the client or in
  intermediate calculations (e.g. `amount * 1.1` in some consuming script). Minor units
  as plain integers make the "don't use float" rule mechanical rather than a convention
  people have to remember.
- **`float`/`double` amounts.** Rejected outright per the brief and for the exactness
  reasons above — this is the option the rule exists to rule out.
- **Store major-unit `Decimal` in the DB, convert to minor-unit `int` only at the API
  edge.** Rejected: this creates two representations of the same fact in the same
  process, and a conversion step (with its own rounding) on every read and write for no
  benefit — the DB and wire format might as well agree.

## Consequences

- Every amount field in the schema and every JSON payload uses minor units. Anything
  that displays a human-readable amount (the Streamlit UI in `ui/app.py`, any future
  export) must divide by 100 (or the currency's minor-unit factor) itself —
  `_format_minor()` in `ui/app.py` is the one place that currently does this.
- `amount_minor` is constrained to `int, gt=0` in `ExpenseCreate` — there is no
  representation of a zero or negative amount at the wire boundary; that's a
  validation rule enabled by the integer representation, not a separate design choice.
- `fx_rate` being `Decimal` while amounts are `int` means conversion math is
  `Decimal(amount_minor) * fx_rate`, then an explicit `.quantize(...)` back to an
  integer — one function, one rounding rule, unit-testable without a network call
  (see `docs/ARCHITECTURE.md` §4, edge case 1).
- This does not by itself handle currencies with non-2-decimal minor units (e.g. JPY,
  which has no minor unit, or currencies with 3, like KWD) — the current schema assumes
  a fixed minor-unit factor implicitly wherever an amount is displayed. Out of scope for
  this PoC; would need an explicit per-currency exponent table if this ever supports
  more than display-as-cents currencies.
- Nothing in this codebase should ever cast an amount field to `float`. If a future
  change appears to need that (e.g. for a charting library), the conversion belongs at
  the very last step before rendering, never in a model, schema, or stored value.
