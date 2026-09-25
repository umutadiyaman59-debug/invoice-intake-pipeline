"""Locust load profile for a running stack (e.g. `docker compose up`).

    locust -f loadtest/locustfile.py --host http://localhost:8000 --headless -u 50 -r 10 -t 2m \
           --csv loadtest/results/compose

Traffic mix: 70% invoices, 30% tickets, drawn from samples/. Each simulated client polls its job
until it reaches a terminal state and reports the end-to-end time as a custom "e2e" request type,
so the Locust report shows ingest latency and queue-to-result latency side by side.
"""

import os
import random
import time
from pathlib import Path

from locust import HttpUser, between, task

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
INVOICES = [p.read_text(encoding="utf-8") for p in sorted((SAMPLES / "invoices").glob("*.txt"))]
TICKETS = [p.read_text(encoding="utf-8") for p in sorted((SAMPLES / "tickets").glob("*.txt"))]
API_KEY = os.environ.get("INTAKE_API_KEY", "change-me")
TERMINAL = {"completed", "needs_review", "failed"}


class IntakeClient(HttpUser):
    wait_time = between(0.2, 1.0)

    def _submit_and_wait(self, path: str, content: str, kind: str) -> None:
        headers = {"X-API-Key": API_KEY}
        started = time.perf_counter()
        with self.client.post(path, json={"content": content}, headers=headers, catch_response=True,
                              name=f"POST {path}") as r:
            if r.status_code != 202:
                r.failure(f"unexpected {r.status_code}")
                return
            status_url = r.json()["status_url"]
        deadline = started + 120
        while time.perf_counter() < deadline:
            job = self.client.get(status_url, headers=headers, name="GET /v1/jobs/{id}").json()
            if job["status"] in TERMINAL:
                self.environment.events.request.fire(
                    request_type="e2e", name=f"{kind} -> {job['status']}",
                    response_time=(time.perf_counter() - started) * 1000, response_length=0,
                    exception=None if job["status"] != "failed" else RuntimeError(job.get("error")),
                    context={},
                )
                return
            time.sleep(0.25)
        self.environment.events.request.fire(request_type="e2e", name=f"{kind} -> timeout",
                                             response_time=120_000, response_length=0,
                                             exception=TimeoutError("job did not finish"), context={})

    @task(7)
    def invoice(self):
        self._submit_and_wait("/v1/invoices", random.choice(INVOICES), "invoice")

    @task(3)
    def ticket(self):
        self._submit_and_wait("/v1/tickets", random.choice(TICKETS), "ticket")
