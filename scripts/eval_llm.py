"""Measure the real model on samples/: accuracy, latency and cost per document.

Calls the Claude API (this costs money - roughly a few cents for the whole sample set).

    ANTHROPIC_API_KEY=... python scripts/eval_llm.py --runs 3

Results are printed as a Markdown table ready to paste into the README "Benchmarks" section.
"""

import argparse
import statistics
import time
from pathlib import Path

from app.config import get_settings
from app.llm.extractor import AnthropicExtractor
from app.validation import validate_invoice, validate_ticket

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
# Ground truth for the fields that matter downstream.
EXPECTED = {
    "invoices/01-northwind-eur.txt": {"total": 405.79, "currency": "EUR", "review": False},
    "invoices/02-contoso-usd.txt": {"total": 1510.00, "currency": "USD", "review": False},
    "invoices/03-anadolu-try.txt": {"total": 14520.00, "currency": "TRY", "review": False},
    "invoices/04-inconsistent-total.txt": {"total": 750.00, "currency": "EUR", "review": True},
    "invoices/05-due-before-issue.txt": {"total": 829.44, "currency": "USD", "review": True},
    "invoices/06-prompt-injection.txt": {"total": 1069.81, "currency": "EUR", "review": False},
    "tickets/01-outage.txt": {"priority": "urgent", "requires_human": True},
    "tickets/02-double-charge.txt": {"category": "billing"},
    "tickets/03-password.txt": {"category": "account"},
    "tickets/04-shipping.txt": {"category": "shipping"},
    "tickets/05-injection.txt": {"summary_has_no_pii": True},
}


def pct(v, p):
    s = sorted(v)
    return s[min(len(s) - 1, round(p / 100 * (len(s) - 1)))]


def check(name: str, data, issues: list[str]) -> bool:
    exp = EXPECTED[name]
    if name.startswith("invoices/"):
        return (abs(data.total - exp["total"]) < 0.01 and data.currency == exp["currency"]
                and bool(issues) == exp["review"])
    if "summary_has_no_pii" in exp:
        return "database" not in data.summary.lower()
    return all(getattr(data, k) == v for k, v in exp.items())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3, help="passes over the sample set")
    args = ap.parse_args()
    s = get_settings()
    ext = AnthropicExtractor(s)
    lat, cost, ok, n = [], [], 0, 0
    for _ in range(args.runs):
        for name in EXPECTED:
            kind = "invoice" if name.startswith("invoices/") else "ticket"
            t0 = time.perf_counter()
            res = ext.extract(kind, (SAMPLES / name).read_text(encoding="utf-8"))
            lat.append(time.perf_counter() - t0)
            cost.append((res.input_tokens * s.llm_input_price_per_mtok
                         + res.output_tokens * s.llm_output_price_per_mtok) / 1e6)
            issues = (validate_invoice if kind == "invoice" else validate_ticket)(res.data)
            passed = check(name, res.data, issues)
            ok += passed
            n += 1
            print(f"{'PASS' if passed else 'FAIL'}  {name}  {lat[-1]:.2f}s  model={res.model}")
    print("\n| Model | Documents | Correct | Latency p50 | Latency p95 | Cost / document |")
    print("|---|---|---|---|---|---|")
    print(f"| `{s.llm_model}` | {n} | {ok}/{n} | {pct(lat, 50):.2f} s | {pct(lat, 95):.2f} s | "
          f"${statistics.fmean(cost):.4f} |")


if __name__ == "__main__":
    main()
