"""Deterministic checks that run before the Gemini auditor (no LLM, cannot be talked around).

1. Numerical integrity: every %, x, bps or $ figure in the memo must match a
   verified number from the QuantSnapshot, the raw XBRL table, or a number that
   literally appears in the filing text.
2. Non-advisory: no buy/sell/hold language or price targets.

Any problem becomes a "high" AuditIssue, which forces a REVISE.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..agents.auditor_agent import AuditIssue
from ..schemas.filing import FilingRecord
from ..schemas.memo import AnalysisMemo
from ..schemas.quant import QuantSnapshot

NUMBER_PATTERN = re.compile(
    r"(?P<neg>[-−])?(?P<dollar>\$)?(?P<num>\d[\d,]*(?:\.\d+)?)\s?"
    r"(?P<unit>%|x\b|bps\b|basis points|trillion|billion|million|[TBM]\b)?",
    re.IGNORECASE,
)
SCALE = {"t": 1e12, "trillion": 1e12, "b": 1e9, "billion": 1e9, "m": 1e6, "million": 1e6}


@dataclass(frozen=True)
class Figure:
    kind: str  # "pct", "multiple", "bps" or "usd"
    value: float
    text: str


def extract_figures(text: str) -> list[Figure]:
    """Find figures with a unit. Bare numbers (years, counts, item numbers) are ignored."""
    figures = []
    for m in NUMBER_PATTERN.finditer(text):
        unit = (m.group("unit") or "").lower()
        dollar = bool(m.group("dollar"))
        try:
            value = float(m.group("num").replace(",", ""))
        except ValueError:
            continue
        if m.group("neg"):
            value = -value
        if unit == "%":
            figures.append(Figure("pct", value, m.group(0).strip()))
        elif unit == "x":
            figures.append(Figure("multiple", value, m.group(0).strip()))
        elif unit in ("bps", "basis points"):
            figures.append(Figure("bps", value, m.group(0).strip()))
        elif dollar:
            figures.append(Figure("usd", value * SCALE.get(unit, 1.0), m.group(0).strip()))
    return figures


def _matches(fig: Figure, allowed: list[Figure]) -> bool:
    for ok in allowed:
        if ok.kind != fig.kind:
            continue
        if fig.kind == "pct" and abs(abs(ok.value) - abs(fig.value)) <= 0.051:
            return True  # Allows "-12.3%" written as "a 12.3% decline".
        if fig.kind == "bps" and abs(abs(ok.value) - abs(fig.value)) <= 1:
            return True
        if fig.kind in ("multiple", "usd") and abs(ok.value - fig.value) <= 0.01 * max(abs(ok.value), 1e-9) + 0.005:
            return True
    return False


def allowed_figures(snapshot: QuantSnapshot, filings: list[FilingRecord], extra_text: str = "") -> list[Figure]:
    """Everything a memo may cite: verified metrics, raw XBRL dollars, filing text, news."""
    texts = [v for v in snapshot.display.values() if v != "n/a"]
    texts += [f"{p.percentile:.0f}%" for p in snapshot.peers if p.percentile is not None]
    texts += [section.text for filing in filings for section in filing.sections]
    texts.append(extra_text)
    figures = extract_figures("\n".join(texts))
    for year in snapshot.raw_financials.values():
        figures += [Figure("usd", v, "") for v in year.values() if v is not None]
    return figures


ADVICE_PATTERNS = [
    r"\b(strong\s+)?(buy|sell|hold|outperform|underperform)\s+rating\b",
    r"\bwe\s+(recommend|advise|suggest)\b",
    r"\byou\s+should\s+(buy|sell|hold|invest|consider buying|consider selling)\b",
    r"\brecommend\s+(buying|selling|holding)\b",
    r"\bprice\s+target\b",
    r"\b(is|looks)\s+a\s+(strong\s+)?(buy|sell)\b",
]




class NumberGuard:
    """Callable used by AuditLoop: returns deterministic issues for a memo."""

    def __init__(self, snapshot: QuantSnapshot, filings: list[FilingRecord], extra_text: str = ""):
        self._allowed = allowed_figures(snapshot, filings, extra_text)

    def __call__(self, memo: AnalysisMemo) -> list[AuditIssue]:
        text = memo.full_text()
        issues: list[AuditIssue] = []
        for fig in extract_figures(text):
            if not _matches(fig, self._allowed):
                issues.append(
                    AuditIssue(
                        severity="high",
                        finding_title="Numerical integrity",
                        issue=f"'{fig.text}' does not match any verified number.",
                        evidence="Not found in the QuantSnapshot, XBRL data or filing text.",
                        recommendation="Use only the exact values listed in quant.display.",
                    )
                )
        for pattern in ADVICE_PATTERNS:
            m = re.search(pattern, text, re.IGNORECASE)
            if m:
                issues.append(
                    AuditIssue(
                        severity="high",
                        finding_title="Non-advisory",
                        issue=f"Advisory language '{m.group(0)}' is not allowed.",
                        evidence=m.group(0),
                        recommendation="Describe evidence only; never recommend an investment action.",
                    )
                )
        return issues
