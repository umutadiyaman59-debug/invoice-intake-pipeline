"""Pydantic contracts: public API models and the structured-output schemas the LLM must satisfy."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

# ---------------------------------------------------------------- API ----


class IngestRequest(BaseModel):
    content: str = Field(min_length=1, description="Raw document text (email body, OCR output, form text).")
    source: Literal["email", "upload", "api"] = "api"
    metadata: dict[str, str] = Field(default_factory=dict, max_length=20)


class JobAccepted(BaseModel):
    job_id: str
    status: str
    status_url: str


class JobView(BaseModel):
    job_id: str
    kind: str
    status: str
    result: dict | None = None
    issues: list[str] = Field(default_factory=list)
    error: str | None = None
    attempts: int
    model: str | None = None
    cost_usd: float | None = None
    created_at: datetime
    completed_at: datetime | None = None


# ------------------------------------------------ LLM structured outputs ----


class LineItem(BaseModel):
    description: str
    quantity: float
    unit_price: float
    amount: float = Field(description="Line total as printed on the document.")


class InvoiceExtraction(BaseModel):
    vendor_name: str
    vendor_tax_id: str | None = Field(description="VAT / tax number if printed, otherwise null.")
    invoice_number: str
    issue_date: str = Field(description="ISO 8601 date, YYYY-MM-DD.")
    due_date: str | None = Field(description="ISO 8601 date, YYYY-MM-DD, or null if absent.")
    currency: str = Field(description="ISO 4217 code, e.g. EUR, USD, TRY.")
    line_items: list[LineItem]
    subtotal: float
    tax_total: float
    total: float


class TicketTriage(BaseModel):
    category: Literal["billing", "technical", "account", "shipping", "other"]
    priority: Literal["low", "medium", "high", "urgent"]
    sentiment: Literal["negative", "neutral", "positive"]
    language: str = Field(description="ISO 639-1 code of the customer's message.")
    summary: str = Field(description="One-sentence summary for the agent queue, max 200 characters.")
    requires_human: bool
