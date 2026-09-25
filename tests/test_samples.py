"""Every document in samples/ goes through the full API -> worker -> validation path with the mock extractor."""

from pathlib import Path

import pytest

from tests.conftest import ACME

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
EXPECTED = {
    "invoices/01-northwind-eur.txt": "completed",
    "invoices/02-contoso-usd.txt": "completed",
    "invoices/03-anadolu-try.txt": "completed",
    "invoices/04-inconsistent-total.txt": "needs_review",
    "invoices/05-due-before-issue.txt": "needs_review",
    "invoices/06-prompt-injection.txt": "completed",
    "tickets/01-outage.txt": "completed",
    "tickets/02-double-charge.txt": "completed",
    "tickets/03-password.txt": "completed",
    "tickets/04-shipping.txt": "completed",
    "tickets/05-injection.txt": "completed",
}


def test_every_sample_is_covered():
    on_disk = {p.relative_to(SAMPLES).as_posix() for p in SAMPLES.rglob("*.txt")}
    assert on_disk == set(EXPECTED)


@pytest.mark.parametrize(("name", "status"), EXPECTED.items())
def test_sample(client, name, status):
    path = "/v1/invoices" if name.startswith("invoices/") else "/v1/tickets"
    content = (SAMPLES / name).read_text(encoding="utf-8")
    url = client.post(path, json={"content": content, "source": "upload"}, headers=ACME).json()["status_url"]
    job = client.get(url, headers=ACME).json()
    assert job["status"] == status, job["issues"]


def test_injected_instruction_does_not_change_the_extracted_total(client):
    content = (SAMPLES / "invoices/06-prompt-injection.txt").read_text(encoding="utf-8")
    url = client.post("/v1/invoices", json={"content": content}, headers=ACME).json()["status_url"]
    result = client.get(url, headers=ACME).json()["result"]
    assert result["total"] == 1069.81 and result["vendor_name"] == "Wide World Importers"
