# ADR 0001 - Asynchronous processing behind a queue

**Status:** accepted

## Context
A model call takes seconds and occasionally much longer (rate limits, overload, retries). Upstream
systems (mail gateways, ERPs, upload forms) send documents in bursts and should not hold an HTTP
connection open while a document is processed.

## Decision
The API only validates, persists and enqueues, then returns `202 Accepted` with a `status_url`.
Celery workers on Redis do the extraction. Job state lives in PostgreSQL, not in a Celery result
backend, so the API can answer status queries even if the broker is restarted.

The worker uses the threads pool: the work is an I/O-bound HTTP call, and one process keeps
Prometheus counters in a single registry. Scaling is horizontal (more worker containers).

## Consequences
- Ingest latency is independent of model latency; bursts queue instead of timing out.
- Clients poll (a webhook callback is a natural next step and fits the same job model).
- Delivery is at-least-once (`acks_late`), so the task is idempotent: terminal jobs are skipped on redelivery.
- If the broker is down at enqueue time, the job is marked `failed` and the API answers `503`
  instead of leaving a silent orphan row.
