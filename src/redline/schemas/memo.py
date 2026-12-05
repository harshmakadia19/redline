from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .quant import QuantReport


class MemoFinding(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    category: str = Field(min_length=1)
    title: str = Field(min_length=1)
    severity: Literal["low", "medium", "high", "critical"]
    description: str = Field(min_length=1)
    evidence: str = Field(min_length=1)
    source_section: str = Field(min_length=1)
    recommendation: str = Field(min_length=1)


# The eight sections of the blueprint's 360-degree research memo.
MEMO_SECTIONS: tuple[tuple[str, str], ...] = (
    ("overview", "Executive Company Overview & Moat"),
    ("revenue_drivers", "Revenue & Segment Drivers"),
    ("financial_health", "Financial Health & Earnings Quality"),
    ("capital_allocation", "Capital Allocation & Insider Signals"),
    ("peer_valuation", "Peer Valuation Context"),
    ("bull_case", "Bull Case"),
    ("bear_case", "Bear Case & Red Flags"),
    ("claims_vs_reality", "Claims vs. Reality Check"),
)


class AnalysisMemo(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    company_name: str = Field(min_length=1)
    filing_accession_number: str = Field(min_length=1)
    executive_summary: str = Field(min_length=1)
    findings: list[MemoFinding] = Field(default_factory=list)
    quantitative_analysis: QuantReport | None = None
    # 360-degree research sections (empty for the older CIK-only analyze path).
    overview: str = ""
    revenue_drivers: str = ""
    financial_health: str = ""
    capital_allocation: str = ""
    peer_valuation: str = ""
    bull_case: str = ""
    bear_case: str = ""
    claims_vs_reality: str = ""
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def full_text(self) -> str:
        """All prose in the memo, used by the deterministic number check."""
        parts = [self.executive_summary]
        parts += [getattr(self, key) for key, _ in MEMO_SECTIONS]
        parts += [f"{f.title}. {f.description}" for f in self.findings]
        return "\n\n".join(p for p in parts if p)
