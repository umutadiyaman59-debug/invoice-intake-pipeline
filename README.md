# Invoice intake pipeline

[![CI](https://github.com/umutadiyaman59-debug/invoice-intake-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/umutadiyaman59-debug/invoice-intake-pipeline/actions/workflows/ci.yml)

![Invoice discrepancy](docs/review.webp)

## A €38.38 discrepancy

The [synthetic invoice](samples/invoices/04-inconsistent-total.txt) lists four €149.50 sensors, €113.62 tax and a €750.00 total. The expected total is €711.62. Run `python -m scripts.replay` from the repository root after installing the project to compare the extracted record with a corrected copy.

The script reports the median time per validation over seven batches of 10,000 calls. It measures a single rule set on a previously parsed invoice, excluding the model, database, queue and network.

## Design

Asynchronous intake service that turns unstructured supplier invoices and customer-support messages
into validated, typed records using Claude - built the way it would run in production: queued,
idempotent, multi-tenant, observable, and safe to fail.

> **What this repository is.** A reference implementation, not a client deliverable. Everything
> here runs on your machine with one command, and the sample documents are synthetic. No figures in
> this README are invented: the only numbers quoted are ones you can reproduce with the scripts below.

```
POST /v1/invoices  ──►  202 Accepted  ──►  queue  ──►  Claude (structured output)  ──►  business rules  ──►  completed | needs_review | failed
```

## Why it is built this way

| Concern | How it is handled |
|---|---|
| Model calls are slow and bursty | API returns `202` in milliseconds; Celery workers on Redis do the work ([ADR 0001](docs/adr/0001-async-queue.md)) |
| Parsing free text is fragile | Claude structured outputs validated against Pydantic models ([ADR 0002](docs/adr/0002-structured-outputs-and-validation.md)) |
| A well-formed answer can still be wrong | Deterministic checks: line totals, subtotal + tax = total, ISO dates and currency, due ≥ issue |
| Documents may contain instructions | Treated as untrusted data (`<document>` tags, system rule); the validator is the backstop |
| Providers fail | Typed error classes, exponential backoff, bounded retries, dead-letter list ([ADR 0003](docs/adr/0003-failure-handling.md)) |
| Model declines a request | Server-side refusal fallback (`fallbacks: "default"`), then `needs_review` |
| Clients retry | `Idempotency-Key` per tenant, race-safe via a unique constraint |
| Several customers share one deployment | Per-tenant API keys (constant-time compare), tenant-scoped reads, per-tenant rate limits |
| "Is it working?" | JSON logs with request IDs; Prometheus metrics for stage latency, tokens, cost, retries, dead letters |

Architecture diagrams (request flow and job lifecycle): [docs/architecture.md](docs/architecture.md).

## Quick start

```bash
cp .env.example .env            # LLM_PROVIDER=mock runs fully offline, no API key needed
docker compose up --build       # postgres, redis, migrate, api, worker, flower
```

```bash
curl -s -X POST localhost:8000/v1/invoices \
  -H "X-API-Key: change-me" -H "Idempotency-Key: inv-0042" -H "Content-Type: application/json" \
  -d "{\"content\": $(python -c 'import json;print(json.dumps(open("samples/invoices/01-northwind-eur.txt").read()))')}"
# {"job_id":"…","status":"queued","status_url":"/v1/jobs/…"}

curl -s localhost:8000/v1/jobs/<job_id> -H "X-API-Key: change-me"
```

To use Claude, set `LLM_PROVIDER=anthropic` and `ANTHROPIC_API_KEY` in `.env`. The default model is
`claude-opus-5`; override with `LLM_MODEL`.

| URL | What |
|---|---|
| http://localhost:8000/docs | OpenAPI / Swagger UI |
| http://localhost:8000/metrics | API metrics (Prometheus) |
| http://localhost:9100/metrics | Worker metrics (Prometheus) |
| http://localhost:5555 | Flower (queue and worker dashboard) |

## API

| Method | Path | Description |
|---|---|---|
| `POST` | `/v1/invoices` | Queue an invoice for extraction. Headers: `X-API-Key`, optional `Idempotency-Key` |
| `POST` | `/v1/tickets` | Queue a support message for triage (category, priority, sentiment, language, summary) |
| `GET` | `/v1/jobs/{id}` | Job status, result, validation issues, attempts, model, cost |
| `GET` | `/v1/admin/dead-letters` | Dead-lettered jobs for the calling tenant |
| `GET` | `/healthz`, `/readyz` | Liveness; readiness (checks the database) |

Job statuses: `queued` → `processing` → `completed` | `needs_review` | `failed`.

Example `needs_review` result for `samples/invoices/04-inconsistent-total.txt`:

```json
{
  "status": "needs_review",
  "issues": ["total: subtotal + tax_total (711.62) != total 750.0"],
  "result": {"invoice_number": "INV-2024-0043", "subtotal": 598.0, "tax_total": 113.62, "total": 750.0, "...": "..."}
}
```

## Repository layout

```
app/
  api/            routes (v1), auth + rate-limit dependencies
  llm/            Claude extractor (structured outputs, refusal fallback), offline mock, prompts
  worker/         Celery app and the process_job task (retries, dead letters)
  config.py       12-factor settings (environment variables)
  models.py       Job table            schemas.py   API + LLM output contracts
  validation.py   business rules       infra.py     Redis rate limiter + dead-letter list
  observability.py  structlog + Prometheus
migrations/       Alembic (schema is tested against the models)
samples/          synthetic invoices and tickets, incl. inconsistent and prompt-injection cases
loadtest/         Locust profile for a running stack
scripts/eval_llm.py  accuracy / latency / cost of the real model on samples/
docs/             architecture diagrams and ADRs
tests/            42 tests, no network required
```

## Testing

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest
```

The suite runs without Docker, Redis or an API key (SQLite, in-memory broker, eager Celery, mock
extractor). It covers the API contract, idempotency and tenant isolation, rate limiting, retries
and dead-lettering, refusal handling, the Claude request shape and error classification (against a
fake client), every sample document end to end, and that the Alembic history matches the models and
downgrades cleanly.

## Benchmarks

Numbers are only meaningful for a stated setup, so this repository ships the tools rather than a
table of claims. Run them and paste the output here.

**Model quality, latency and cost** (calls the Claude API; a few cents for the sample set):

```bash
ANTHROPIC_API_KEY=... python scripts/eval_llm.py --runs 3
```

Prints per-document pass/fail against ground truth and a Markdown row with p50/p95 latency and
cost per document, computed from the `usage` the API returns.

**Throughput and tail latency of the pipeline** (against `docker compose up`):

```bash
pip install -e ".[load]"
INTAKE_API_KEY=change-me locust -f loadtest/locustfile.py --host http://localhost:8000 \
  --headless -u 50 -r 10 -t 2m --csv loadtest/results/compose
```

Reports ingest latency (`POST`) and end-to-end latency (`e2e`: submit → terminal state) at p50/p95/p99.
With `LLM_PROVIDER=mock` and `MOCK_LATENCY_MS` set, the result isolates the pipeline's own overhead;
with `anthropic` it reflects real model latency and your account's rate limits.

## Production notes

- Replace `API_KEYS` with keys from a secret manager; rotate by listing old and new keys together.
- Run `alembic upgrade head` as a one-off job before rolling out API and worker (the `migrate` service does this in Compose).
- Scale workers horizontally; per-worker concurrency is `WORKER_CONCURRENCY` threads.
- Redis `visibility_timeout` (900 s) must exceed the longest task including retries.
- `payload` is stored for reprocessing and audit. Add a retention job if documents contain personal data.

## License

MIT
