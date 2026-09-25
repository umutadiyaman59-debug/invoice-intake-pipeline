# ADR 0003 - Failure handling: retries, review queue, dead letters

**Status:** accepted

## Context
Failures differ in kind, and each needs a different response.

## Decision

| Failure | Examples | Handling |
|---|---|---|
| Transient | 429, 5xx, 529 overloaded, timeouts, connection errors | Celery retry with exponential backoff (`TASK_RETRY_BASE_S * 2^n`, capped at 120 s), up to `TASK_MAX_RETRIES` |
| Permanent | 400/401, truncated output, unparseable output | `failed` immediately, copy to the dead-letter list |
| Retries exhausted | Sustained provider outage | `failed`, copy to the dead-letter list |
| Model declined | Policy refusal | Server-side fallback first (`fallbacks: "default"`); if the chain still declines, `needs_review` |
| Business-rule violation | Totals don't add up, due before issue | `needs_review` with `issues` |

SDK-level retries are disabled (`max_retries=0`) so that Celery is the single owner of retry
policy: attempts are counted on the job row and visible in metrics (`intake_task_retries_total`).

## Consequences
- Operators get one place to look for jobs that need attention: `needs_review` (a human decision) and
  `failed` / `GET /v1/admin/dead-letters` (an operational problem).
- Every path is covered by tests in `tests/test_reliability.py` and `tests/test_extractor.py`.
