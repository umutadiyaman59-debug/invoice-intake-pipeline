"""Celery application. Reliability settings favour at-least-once delivery.

The worker runs with the threads pool (`--pool threads`, see docker-compose.yml): the work is an
I/O-bound HTTP call to the LLM, and a single process keeps the Prometheus counters in one registry.
Celery's hard/soft time limits are prefork-only, so the per-call bound is the LLM client timeout
(`LLM_TIMEOUT_S`) plus the bounded retry schedule.
"""

from celery import Celery
from celery.signals import worker_init

from app.config import get_settings
from app.observability import configure_logging

settings = get_settings()

celery = Celery("intake", broker=settings.broker_url, include=["app.worker.tasks"])
celery.conf.update(
    task_serializer="json",
    accept_content=["json"],
    task_default_queue="intake",
    task_acks_late=True,  # ack only after the task finishes: a crashed worker's job is redelivered
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,  # fair dispatch for long LLM calls
    broker_connection_retry_on_startup=True,
    task_ignore_result=True,  # job state lives in PostgreSQL, not in a result backend
)
if settings.broker_url.startswith(("redis://", "rediss://")):
    # Redis redelivers unacked tasks after this window: it must exceed the longest task + retries.
    celery.conf.broker_transport_options = {"visibility_timeout": 900}


@worker_init.connect
def _init_worker(**_):
    configure_logging(settings.log_level)
    if settings.worker_metrics_port:
        from prometheus_client import start_http_server

        start_http_server(settings.worker_metrics_port)
