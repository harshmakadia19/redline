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


class AnalysisMemo(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    company_name: str = Field(min_length=1)
    filing_accession_number: str = Field(min_length=1)
    executive_summary: str = Field(min_length=1)
    findings: list[MemoFinding] = Field(default_factory=list)
    quantitative_analysis: QuantReport | None = None
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
