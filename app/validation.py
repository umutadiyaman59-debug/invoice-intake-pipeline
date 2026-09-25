"""Deterministic business-rule validation applied AFTER schema validation.

Schema validation (Pydantic) proves the LLM output has the right shape.
These rules prove it is internally consistent. Any violation routes the
job to `needs_review` instead of silently posting bad data downstream.
"""

import re
from datetime import date

from app.schemas import InvoiceExtraction, TicketTriage

MONEY_TOL = 0.02
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


def _parse_date(value: str | None, field: str, issues: list[str]) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        issues.append(f"{field}: not an ISO 8601 date ({value!r})")
        return None


def validate_invoice(inv: InvoiceExtraction) -> list[str]:
    issues: list[str] = []
    if not CURRENCY_RE.match(inv.currency):
        issues.append(f"currency: expected ISO 4217 code, got {inv.currency!r}")
    if not inv.line_items:
        issues.append("line_items: invoice has no line items")

    for i, li in enumerate(inv.line_items):
        if li.quantity <= 0:
            issues.append(f"line_items[{i}].quantity: must be positive")
        if abs(li.quantity * li.unit_price - li.amount) > MONEY_TOL:
            issues.append(f"line_items[{i}]: quantity x unit_price != amount")

    line_sum = round(sum(li.amount for li in inv.line_items), 2)
    if abs(line_sum - inv.subtotal) > MONEY_TOL * max(1, len(inv.line_items)):
        issues.append(f"subtotal: {inv.subtotal} != sum of line items {line_sum}")
    if abs(inv.subtotal + inv.tax_total - inv.total) > MONEY_TOL:
        issues.append(f"total: subtotal + tax_total ({inv.subtotal + inv.tax_total:.2f}) != total {inv.total}")
    if inv.total < 0:
        issues.append("total: negative totals require manual approval")

    issued = _parse_date(inv.issue_date, "issue_date", issues)
    due = _parse_date(inv.due_date, "due_date", issues)
    if issued and due and due < issued:
        issues.append("due_date: earlier than issue_date")
    return issues


def validate_ticket(t: TicketTriage) -> list[str]:
    issues: list[str] = []
    if t.priority == "urgent" and not t.requires_human:
        issues.append("priority: urgent tickets must be routed to a human")
    if len(t.summary) > 200:
        issues.append("summary: longer than 200 characters")
    if not re.fullmatch(r"[a-z]{2}", t.language):
        issues.append(f"language: expected ISO 639-1 code, got {t.language!r}")
    return issues
