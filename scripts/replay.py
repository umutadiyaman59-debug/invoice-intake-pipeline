"""Time just the deterministic validation step on a synthetic extracted record."""
from statistics import median
from timeit import repeat

from app.schemas import InvoiceExtraction
from app.validation import validate_invoice

if __name__ == "__main__":
    invoice = InvoiceExtraction(
        vendor_name="Northwind Components GmbH", vendor_tax_id="DE811569869",
        invoice_number="INV-2024-0043", issue_date="2026-08-20", due_date="2026-09-19",
        currency="EUR", subtotal=598, tax_total=113.62, total=750,
        line_items=[dict(description="Industrial sensor", quantity=4, unit_price=149.5, amount=598)],
    )
    issues = validate_invoice(invoice)
    if len(issues) != 1 or not issues[0].startswith("total:"):
        raise RuntimeError(issues)
    if validate_invoice(invoice.model_copy(update={"total": 711.62})):
        raise RuntimeError("Correct total rejected")
    print(issues[0], "-> needs_review")
    timings = repeat(lambda: validate_invoice(invoice), number=10000, repeat=7)
    print(f"Median over 7 batches of 10,000 checks: {median(timings) * 100:.2f} us/check")
