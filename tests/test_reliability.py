"""Retry, dead-letter and refusal behaviour of the worker, with a controllable fake extractor."""

import pytest

from app.api import deps
from app.infra import _memory_dlq
from app.llm import ExtractionRefused, TransientLLMError
from app.llm.extractor import MockExtractor
from app.worker import tasks
from tests.conftest import ACME, GOOD_INVOICE


class Flaky:
    """Fails with a transient error `fail_times` times, then delegates to the mock."""

    def __init__(self, fail_times: int):
        self.fail_times = fail_times
        self.calls = 0

    def extract(self, kind, content):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise TransientLLMError("529 overloaded")
        return MockExtractor().extract(kind, content)


class Refusing:
    def extract(self, kind, content):
        raise ExtractionRefused("policy")


@pytest.fixture
def use_extractor(monkeypatch):
    def _set(ext):
        monkeypatch.setattr(tasks, "get_extractor", lambda: ext)
        return ext

    return _set


def _job(client, content=GOOD_INVOICE):
    url = client.post("/v1/invoices", json={"content": content}, headers=ACME).json()["status_url"]
    return client.get(url, headers=ACME).json()


def test_transient_errors_are_retried_then_succeed(client, use_extractor):
    ext = use_extractor(Flaky(fail_times=2))
    job = _job(client)
    assert job["status"] == "completed"
    assert ext.calls == 3
    assert job["attempts"] == 3


def test_exhausted_retries_dead_letter(client, use_extractor):
    _memory_dlq.clear()
    ext = use_extractor(Flaky(fail_times=99))
    job = _job(client)
    assert job["status"] == "failed"
    assert ext.calls == tasks.settings.task_max_retries + 1
    assert _memory_dlq and _memory_dlq[-1]["job_id"] == job["job_id"]
    dlq = client.get("/v1/admin/dead-letters", headers=ACME).json()
    assert dlq[0]["job_id"] == job["job_id"]


def test_refusal_routes_to_review(client, use_extractor):
    use_extractor(Refusing())
    job = _job(client)
    assert job["status"] == "needs_review"
    assert "declined" in job["issues"][0]


def test_redelivered_terminal_job_is_skipped(client):
    job = _job(client)
    assert tasks.process_job.apply(args=[job["job_id"]]).result == "skipped"


def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(deps, "_limiter", deps.RateLimiter(per_minute=2))
    codes = [client.post("/v1/tickets", json={"content": "hi"}, headers=ACME).status_code for _ in range(3)]
    assert codes == [202, 202, 429]
