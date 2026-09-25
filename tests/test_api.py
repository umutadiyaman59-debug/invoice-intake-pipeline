from tests.conftest import ACME, BAD_TOTAL_INVOICE, GLOBEX, GOOD_INVOICE


def _submit(client, path="/v1/invoices", content=GOOD_INVOICE, headers=ACME, **extra):
    return client.post(path, json={"content": content, **extra}, headers=headers)


def test_requires_api_key(client):
    assert client.post("/v1/invoices", json={"content": "x"}).status_code == 401
    assert _submit(client, headers={"X-API-Key": "wrong"}).status_code == 401


def test_invoice_happy_path(client):
    r = _submit(client)
    assert r.status_code == 202
    job = client.get(r.json()["status_url"], headers=ACME).json()
    assert job["status"] == "completed"
    assert job["result"]["invoice_number"] == "INV-2024-0042"
    assert job["result"]["total"] == 405.79
    assert job["issues"] == []
    assert job["cost_usd"] > 0


def test_inconsistent_totals_go_to_review(client):
    job_url = _submit(client, content=BAD_TOTAL_INVOICE).json()["status_url"]
    job = client.get(job_url, headers=ACME).json()
    assert job["status"] == "needs_review"
    assert any("total" in i for i in job["issues"])


def test_idempotency_key_returns_same_job(client):
    h = {**ACME, "Idempotency-Key": "order-77"}
    first = _submit(client, headers=h)
    second = _submit(client, headers=h)
    assert first.json()["job_id"] == second.json()["job_id"]
    assert second.headers.get("Idempotent-Replayed") == "true"


def test_idempotency_is_scoped_per_tenant(client):
    a = _submit(client, headers={**ACME, "Idempotency-Key": "same"}).json()["job_id"]
    b = _submit(client, headers={**GLOBEX, "Idempotency-Key": "same"}).json()["job_id"]
    assert a != b


def test_tenant_isolation(client):
    job_url = _submit(client).json()["status_url"]
    assert client.get(job_url, headers=GLOBEX).status_code == 404


def test_payload_limits(client):
    assert _submit(client, content="").status_code == 422
    assert _submit(client, content="x" * 60_000).status_code == 413


def test_ticket_triage(client):
    msg = "Our checkout has been down for two hours, this is unacceptable. Fix it immediately."
    job_url = _submit(client, path="/v1/tickets", content=msg).json()["status_url"]
    job = client.get(job_url, headers=ACME).json()
    assert job["status"] == "completed"
    assert job["result"]["priority"] == "urgent"
    assert job["result"]["requires_human"] is True


def test_health_and_metrics(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").status_code == 200
    _submit(client)
    body = client.get("/metrics").text
    assert "intake_jobs_total" in body
    assert "intake_http_request_seconds" in body


def test_request_id_propagates(client):
    r = client.get("/healthz", headers={"X-Request-ID": "abc-123"})
    assert r.headers["X-Request-ID"] == "abc-123"
