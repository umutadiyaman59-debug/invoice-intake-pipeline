"""Structured logging and Prometheus metrics shared by the API and the workers."""

import logging

import structlog
from prometheus_client import Counter, Histogram

JOBS_TOTAL = Counter("intake_jobs_total", "Jobs reaching a terminal state", ["kind", "status"])
JOBS_ACCEPTED = Counter("intake_jobs_accepted_total", "Jobs accepted by the API", ["kind"])
STAGE_SECONDS = Histogram(
    "intake_stage_seconds",
    "Latency per pipeline stage",
    ["stage", "kind"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 4, 8, 16, 32, 64),
)
LLM_TOKENS = Counter("intake_llm_tokens_total", "LLM tokens consumed", ["direction", "model"])
LLM_COST = Counter("intake_llm_cost_usd_total", "Estimated LLM spend in USD", ["model"])
RETRIES = Counter("intake_task_retries_total", "Task retries after transient LLM errors", ["kind"])
DEAD_LETTERS = Counter("intake_dead_letters_total", "Jobs sent to the dead-letter queue", ["kind"])
HTTP_SECONDS = Histogram(
    "intake_http_request_seconds",
    "API request latency",
    ["method", "route", "status"],
    buckets=(0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1),
)


def configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(level=level, format="%(message)s")
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelName(level)),
        cache_logger_on_first_use=True,
    )


log = structlog.get_logger("intake")
