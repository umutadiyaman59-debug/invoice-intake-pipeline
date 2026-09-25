"""Public HTTP API (v1)."""

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import current_tenant, rate_limited_tenant
from app.config import get_settings
from app.db import session_scope
from app.infra import dead_letters
from app.models import Job, JobKind, JobStatus
from app.observability import JOBS_ACCEPTED, log
from app.schemas import IngestRequest, JobAccepted, JobView

router = APIRouter(prefix="/v1", tags=["intake"])


def _accepted(job: Job) -> JobAccepted:
    return JobAccepted(job_id=job.id, status=job.status, status_url=f"/v1/jobs/{job.id}")


def _ingest(kind: JobKind, body: IngestRequest, tenant: str, idem_key: str | None, response: Response):
    settings = get_settings()
    if len(body.content) > settings.max_payload_chars:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "content exceeds max_payload_chars")

    if idem_key:
        with session_scope() as s:
            existing = s.scalar(select(Job).where(Job.tenant_id == tenant, Job.idempotency_key == idem_key))
            if existing is not None:
                response.headers["Idempotent-Replayed"] = "true"
                return _accepted(existing)

    try:
        with session_scope() as s:
            job = Job(tenant_id=tenant, kind=kind, idempotency_key=idem_key, source=body.source,
                      payload=body.content, status=JobStatus.QUEUED)
            s.add(job)
            s.flush()
            accepted = _accepted(job)
    except IntegrityError:  # concurrent request with the same Idempotency-Key won the race
        if not idem_key:
            raise
        with session_scope() as s:
            existing = s.scalar(select(Job).where(Job.tenant_id == tenant, Job.idempotency_key == idem_key))
        if existing is None:
            raise
        response.headers["Idempotent-Replayed"] = "true"
        return _accepted(existing)

    from app.worker.tasks import process_job

    try:
        process_job.delay(accepted.job_id)
    except Exception as exc:  # broker unavailable: fail fast and visibly, never leave a silent orphan
        with session_scope() as s:
            orphan = s.get(Job, accepted.job_id)
            orphan.status, orphan.error = JobStatus.FAILED, f"enqueue failed: {exc}"
        log.error("enqueue_failed", job_id=accepted.job_id, error=str(exc))
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "queue unavailable, retry later") from exc

    JOBS_ACCEPTED.labels(kind).inc()
    log.info("job_accepted", job_id=accepted.job_id, kind=kind, tenant=tenant)
    return accepted


@router.post("/invoices", status_code=status.HTTP_202_ACCEPTED, response_model=JobAccepted)
def ingest_invoice(
    body: IngestRequest,
    response: Response,
    tenant: str = Depends(rate_limited_tenant),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=128),
):
    """Queue an invoice for extraction. Returns immediately; poll `status_url`."""
    return _ingest(JobKind.INVOICE, body, tenant, idempotency_key, response)


@router.post("/tickets", status_code=status.HTTP_202_ACCEPTED, response_model=JobAccepted)
def ingest_ticket(
    body: IngestRequest,
    response: Response,
    tenant: str = Depends(rate_limited_tenant),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=128),
):
    """Queue a customer-support message for triage."""
    return _ingest(JobKind.TICKET, body, tenant, idempotency_key, response)


@router.get("/jobs/{job_id}", response_model=JobView)
def get_job(job_id: str, tenant: str = Depends(current_tenant)):
    with session_scope() as s:
        job = s.get(Job, job_id)
        if job is None or job.tenant_id != tenant:  # never reveal other tenants' jobs
            raise HTTPException(status.HTTP_404_NOT_FOUND, "job not found")
        return JobView(
            job_id=job.id, kind=job.kind, status=job.status, result=job.result, issues=job.issues or [],
            error=job.error, attempts=job.attempts, model=job.model,
            cost_usd=float(job.cost_usd) if job.cost_usd is not None else None,
            created_at=job.created_at, completed_at=job.completed_at,
        )


@router.get("/admin/dead-letters", tags=["ops"])
def list_dead_letters(limit: int = 50, tenant: str = Depends(current_tenant)):
    """Operator view of the dead-letter queue (entries for the caller's tenant only)."""
    with session_scope() as s:
        own = set(s.scalars(select(Job.id).where(Job.tenant_id == tenant, Job.status == JobStatus.FAILED)))
    return [d for d in dead_letters(limit * 5) if d["job_id"] in own][:limit]
