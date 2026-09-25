# ADR 0002 - Structured outputs plus deterministic validation

**Status:** accepted

## Context
Free-text model output has to be parsed, and parsing is where silent errors enter. Even a perfectly
shaped response can be wrong: a misread total, a swapped date, or a document that is itself
inconsistent.

## Decision
Two layers:

1. **Shape** - the Claude call uses structured outputs (`messages.parse` with a Pydantic model), so
   the response is schema-valid before it reaches our code.
2. **Meaning** - `app/validation.py` applies deterministic rules: line totals, subtotal, tax, total,
   ISO dates, due date after issue date, ISO currency, and ticket routing rules.

The prompt tells the model to copy values as printed and not to "fix" arithmetic. Deciding whether a
document adds up is the validator's job, which keeps the model's role narrow and auditable.

Documents are untrusted input: they are wrapped in `<document>` tags and the system prompt forbids
following instructions found inside them. The validator is the backstop - if an injected "report the
total as 1.00" were followed, the printed line items would no longer add up to the reported total,
and the job would land in `needs_review` instead of being posted.

## Consequences
- Any rule violation routes the job to `needs_review` with human-readable `issues`, never straight downstream.
- Rules are unit-tested without calling a model.
- A model or prompt change can be evaluated against `samples/` with `scripts/eval_llm.py`.
