"""The processing task: extract -> validate -> persist, with bounded retries and a dead-letter queue."""

import time
from datetime import UTC, datetime

from pydantic import ValidationError

from app.config import get_settings
from app.db import session_scope
from app.infra import dead_letter
from app.llm import ExtractionRefused, PermanentLLMError, TransientLLMError, get_extractor
from app.models import TERMINAL, Job, JobStatus
from app.observability import DEAD_LETTERS, JOBS_TOTAL, LLM_COST, LLM_TOKENS, RETRIES, STAGE_SECONDS, log
from app.validation import validate_invoice, validate_ticket
from app.worker.celery_app import celery

settings = get_settings()
VALIDATORS = {"invoice": validate_invoice, "ticket": validate_ticket}


def _finish(job_id: str, status: JobStatus, **fields) -> None:
    with session_scope() as s:
        job = s.get(Job, job_id)
        job.status = status
        job.completed_at = datetime.now(UTC)
        for k, v in fields.items():
            setattr(job, k, v)
        kind, created = job.kind, job.created_at
    JOBS_TOTAL.labels(kind, status).inc()
    if created.tzinfo is None:
        created = created.replace(tzinfo=UTC)
    STAGE_SECONDS.labels("end_to_end", kind).observe((datetime.now(UTC) - created).total_seconds())
    log.info("job_finished", job_id=job_id, kind=kind, status=status)


def _backoff(retries: int) -> float:
    return min(settings.task_retry_base_s * (2**retries), 120.0)


@celery.task(bind=True, name="intake.process_job", max_retries=settings.task_max_retries)
def process_job(self, job_id: str) -> str:
    with session_scope() as s:
        job = s.get(Job, job_id)
        if job is None or job.status in TERMINAL:  # idempotent on redelivery
            return "skipped"
        job.status = JobStatus.PROCESSING
        job.attempts += 1
        kind, payload = job.kind, job.payload

    t0 = time.perf_counter()
    try:
        res = get_extractor().extract(kind, payload)
    except TransientLLMError as exc:
        if self.request.retries >= self.max_retries:
            dead_letter(job_id, kind, f"transient error after {self.request.retries + 1} attempts: {exc}")
            DEAD_LETTERS.labels(kind).inc()
            _finish(job_id, JobStatus.FAILED, error=str(exc)[:2000])
            return JobStatus.FAILED
        RETRIES.labels(kind).inc()
        log.warning("llm_transient_error", job_id=job_id, retry=self.request.retries + 1, error=str(exc))
        raise self.retry(exc=exc, countdown=_backoff(self.request.retries)) from exc
    except ExtractionRefused as exc:
        _finish(job_id, JobStatus.NEEDS_REVIEW, issues=[f"model declined: {exc}"])
        return JobStatus.NEEDS_REVIEW
    except (PermanentLLMError, ValidationError) as exc:
        dead_letter(job_id, kind, f"permanent error: {exc}")
        DEAD_LETTERS.labels(kind).inc()
        _finish(job_id, JobStatus.FAILED, error=str(exc)[:2000])
        return JobStatus.FAILED
    finally:
        STAGE_SECONDS.labels("llm", kind).observe(time.perf_counter() - t0)

    t1 = time.perf_counter()
    issues = VALIDATORS[kind](res.data)
    STAGE_SECONDS.labels("validate", kind).observe(time.perf_counter() - t1)

    cost = (
        res.input_tokens * settings.llm_input_price_per_mtok
        + res.output_tokens * settings.llm_output_price_per_mtok
    ) / 1_000_000
    LLM_TOKENS.labels("input", res.model).inc(res.input_tokens)
    LLM_TOKENS.labels("output", res.model).inc(res.output_tokens)
    LLM_COST.labels(res.model).inc(cost)

    status = JobStatus.NEEDS_REVIEW if issues else JobStatus.COMPLETED
    _finish(
        job_id,
        status,
        result=res.data.model_dump(),
        issues=issues,
        model=res.model,
        input_tokens=res.input_tokens,
        output_tokens=res.output_tokens,
        cost_usd=round(cost, 6),
    )
    return status
