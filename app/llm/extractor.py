"""LLM extraction layer.

`AnthropicExtractor` calls Claude with Pydantic structured outputs
(`client.messages.parse(output_format=...)`), so every response is
schema-validated before it reaches our code. `MockExtractor` is a
deterministic, offline stand-in used by tests, CI and local demos.
"""

import re
import time
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel

from app.config import Settings, get_settings
from app.llm.prompts import INVOICE_SYSTEM, TICKET_SYSTEM, wrap_document
from app.schemas import InvoiceExtraction, LineItem, TicketTriage

SCHEMAS: dict[str, type[BaseModel]] = {"invoice": InvoiceExtraction, "ticket": TicketTriage}
SYSTEMS: dict[str, str] = {"invoice": INVOICE_SYSTEM, "ticket": TICKET_SYSTEM}


class TransientLLMError(Exception):
    """Retryable: rate limits, timeouts, 5xx, connection errors."""


class PermanentLLMError(Exception):
    """Not retryable: bad request, auth, output truncated, unparseable output."""


class ExtractionRefused(Exception):
    """The model declined the request (stop_reason == "refusal")."""


@dataclass
class ExtractionResult:
    data: BaseModel
    model: str
    input_tokens: int
    output_tokens: int


class Extractor(Protocol):
    def extract(self, kind: str, content: str) -> ExtractionResult: ...


class AnthropicExtractor:
    def __init__(self, settings: Settings) -> None:
        import anthropic

        self._anthropic = anthropic
        # SDK retries are disabled: Celery owns retry/backoff so attempts are visible and bounded.
        self.client = anthropic.Anthropic(timeout=settings.llm_timeout_s, max_retries=0)
        self.model = settings.llm_model
        self.max_tokens = settings.llm_max_tokens
        self.refusal_fallback = settings.llm_refusal_fallback

    def _parse(self, kind: str, content: str):
        request = dict(
            model=self.model,
            max_tokens=self.max_tokens,
            system=SYSTEMS[kind],
            messages=[{"role": "user", "content": wrap_document(content)}],
            output_format=SCHEMAS[kind],
        )
        if self.refusal_fallback:
            # Server-side fallback: if the model declines on policy grounds, the API re-runs the
            # request on a model chosen for that refusal category, inside the same call.
            return self.client.beta.messages.parse(
                **request, betas=["server-side-fallback-2026-07-01"], fallbacks="default"
            )
        return self.client.messages.parse(**request)

    def extract(self, kind: str, content: str) -> ExtractionResult:
        a = self._anthropic
        try:
            response = self._parse(kind, content)
        except (a.RateLimitError, a.APIConnectionError) as exc:  # APITimeoutError is a subclass
            raise TransientLLMError(str(exc)) from exc
        except a.APIStatusError as exc:
            if exc.status_code >= 500 or exc.status_code in (408, 409):
                raise TransientLLMError(f"{exc.status_code}: {exc.message}") from exc
            raise PermanentLLMError(f"{exc.status_code}: {exc.message}") from exc

        if response.stop_reason == "refusal":
            raise ExtractionRefused(getattr(response.stop_details, "explanation", None) or "declined")
        if response.stop_reason == "max_tokens" or response.parsed_output is None:
            raise PermanentLLMError(f"no parsed output (stop_reason={response.stop_reason})")
        return ExtractionResult(
            data=response.parsed_output,
            model=response.model,  # the model that served the request (a fallback model if one ran)
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )


class MockExtractor:
    """Deterministic parser for the synthetic formats in `samples/`. No network, no cost."""

    model = "mock-extractor"

    def __init__(self, latency_ms: int = 0) -> None:
        self.latency_s = latency_ms / 1000

    def extract(self, kind: str, content: str) -> ExtractionResult:
        if self.latency_s:
            time.sleep(self.latency_s)
        data = self._invoice(content) if kind == "invoice" else self._ticket(content)
        approx_tokens = max(1, len(content) // 4)
        return ExtractionResult(data=data, model=self.model, input_tokens=approx_tokens, output_tokens=120)

    @staticmethod
    def _field(pattern: str, text: str, default: str | None = None) -> str | None:
        m = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        return m.group(1).strip() if m else default

    def _invoice(self, text: str) -> InvoiceExtraction:
        f = self._field
        items = [
            LineItem(description=d.strip(), quantity=float(q), unit_price=float(p), amount=float(a))
            for q, d, p, a in re.findall(r"^\s*(\d+(?:\.\d+)?)\s*x\s*(.+?)\s*@\s*([\d.]+)\s*=\s*([\d.]+)", text, re.M)
        ]
        return InvoiceExtraction(
            vendor_name=f(r"^From:\s*(.+)$", text, "UNKNOWN") or "UNKNOWN",
            vendor_tax_id=f(r"^VAT ID:\s*(\S+)", text),
            invoice_number=f(r"^Invoice\s*#?\s*:?\s*(\S+)", text, "UNKNOWN") or "UNKNOWN",
            issue_date=f(r"^Date:\s*(\S+)", text, "1970-01-01") or "1970-01-01",
            due_date=f(r"^Due:\s*(\S+)", text),
            currency=f(r"^Currency:\s*(\S+)", text, "EUR") or "EUR",
            line_items=items,
            subtotal=float(f(r"^Subtotal:\s*([\d.]+)", text, "0") or 0),
            tax_total=float(f(r"^Tax:\s*([\d.]+)", text, "0") or 0),
            total=float(f(r"^Total:\s*([\d.]+)", text, "0") or 0),
        )

    @staticmethod
    def _ticket(text: str) -> TicketTriage:
        low = text.lower()
        category = (
            "billing" if re.search(r"invoice|charge|refund|payment", low)
            else "technical" if re.search(r"error|bug|crash|down|outage|api", low)
            else "account" if re.search(r"password|login|account", low)
            else "shipping" if re.search(r"delivery|shipping|package", low)
            else "other"
        )
        urgent = bool(re.search(r"outage|down for|security|lawyer|legal action|cannot pay", low))
        high = bool(re.search(r"asap|urgent|immediately", low))
        negative = bool(re.search(r"angry|terrible|unacceptable|worst|frustrat", low))
        return TicketTriage(
            category=category,
            priority="urgent" if urgent else "high" if high else "medium",
            sentiment="negative" if negative else "neutral",
            language="en",
            summary=(f"Customer reports a {category} issue."),
            requires_human=urgent or negative,
        )


def get_extractor(settings: Settings | None = None) -> Extractor:
    settings = settings or get_settings()
    if settings.llm_provider == "anthropic":
        return AnthropicExtractor(settings)
    return MockExtractor(latency_ms=settings.mock_latency_ms)
