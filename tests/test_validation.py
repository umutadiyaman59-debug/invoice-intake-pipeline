from app.schemas import InvoiceExtraction, LineItem, TicketTriage
from app.validation import validate_invoice, validate_ticket


def _inv(**over):
    base = dict(
        vendor_name="Acme", vendor_tax_id=None, invoice_number="1", issue_date="2026-01-10", due_date="2026-02-09",
        currency="EUR", line_items=[LineItem(description="a", quantity=2, unit_price=5, amount=10)],
        subtotal=10, tax_total=2, total=12,
    )
    base.update(over)
    return InvoiceExtraction(**base)


def test_consistent_invoice_passes():
    assert validate_invoice(_inv()) == []


def test_detects_arithmetic_errors():
    issues = validate_invoice(_inv(total=13))
    assert any(i.startswith("total") for i in issues)
    issues = validate_invoice(_inv(line_items=[LineItem(description="a", quantity=2, unit_price=5, amount=11)],
                                   subtotal=11, total=13))
    assert any("quantity x unit_price" in i for i in issues)


def test_detects_bad_dates_and_currency():
    issues = validate_invoice(_inv(currency="euro", issue_date="10/01/2026", due_date="2025-01-01"))
    assert any(i.startswith("currency") for i in issues)
    assert any(i.startswith("issue_date") for i in issues)


def test_due_before_issue():
    assert any(i.startswith("due_date") for i in validate_invoice(_inv(due_date="2026-01-01")))


def test_urgent_ticket_requires_human():
    t = TicketTriage(category="technical", priority="urgent", sentiment="negative", language="en",
                     summary="Outage.", requires_human=False)
    assert validate_ticket(t)
