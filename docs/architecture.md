# Architecture

## Request flow

```mermaid
flowchart LR
    C[Client system] -->|POST /v1/invoices\nX-API-Key, Idempotency-Key| API[FastAPI]
    API -->|auth, rate limit,\nsize check| API
    API -->|insert job: queued| PG[(PostgreSQL)]
    API -->|enqueue job id| R[(Redis broker)]
    API -->|202 + status_url| C
    R --> W[Celery worker]
    W -->|status: processing| PG
    W -->|messages.parse\nPydantic schema| LLM[Claude API]
    LLM -->|typed output| W
    W --> V{Business rules}
    V -->|consistent| OK[completed]
    V -->|violations| RV[needs_review]
    W -->|transient error| RT[retry with\nexponential backoff]
    RT --> W
    W -->|retries exhausted /\npermanent error| DLQ[(Dead-letter list\nin Redis)]
    OK --> PG
    RV --> PG
    DLQ -.->|failed| PG
    C -->|GET /v1/jobs/id| API
```

## Job lifecycle

```mermaid
stateDiagram-v2
    [*] --> queued: API accepted (202)
    queued --> processing: worker picked it up
    processing --> completed: schema valid + rules pass
    processing --> needs_review: rule violation or model declined
    processing --> processing: transient LLM error (retry)
    processing --> failed: retries exhausted / permanent error → DLQ
    queued --> failed: broker unavailable at enqueue (API returns 503)
    completed --> [*]
    needs_review --> [*]
    failed --> [*]
```

## Components

| Component | Responsibility | Notes |
|---|---|---|
| `app/api` | Auth (per-tenant API keys, constant-time compare), rate limiting, idempotency, tenant isolation | Never blocks on the model; returns 202 in milliseconds |
| `app/worker` | Extraction, validation, persistence, retries, dead-lettering | `acks_late` + idempotent task: a crashed worker's job is redelivered and not double-processed |
| `app/llm` | Claude call with structured outputs; offline mock | Documents are wrapped in `<document>` tags and treated as untrusted data |
| `app/validation` | Deterministic arithmetic, date and currency checks | The model reports what is printed; code decides whether it adds up |
| `app/observability` | JSON logs with request IDs, Prometheus metrics | Per-stage latency histograms, token and cost counters |

## Design decisions

- [ADR 0001 - Asynchronous processing behind a queue](adr/0001-async-queue.md)
- [ADR 0002 - Structured outputs plus deterministic validation](adr/0002-structured-outputs-and-validation.md)
- [ADR 0003 - Failure handling: retries, review queue, dead letters](adr/0003-failure-handling.md)
