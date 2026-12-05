from datetime import date
from typing import Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field


class ChangeCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    change_id: str = Field(min_length=1)
    section_id: Literal["1A", "7", "1C", "7A"]
    change_type: Literal["added", "removed", "modified", "moved"]
    prior_heading: str | None = None
    current_heading: str | None = None
    prior_text: str = ""
    current_text: str = ""
    inserted_spans: list[str] = Field(default_factory=list)
    deleted_spans: list[str] = Field(default_factory=list)
    similarity_score: float = Field(ge=0, le=1)
    change_ratio: float = Field(ge=0, le=1)
    materiality_score: int = Field(ge=0, le=100)
    escalation_signals: list[str] = Field(default_factory=list)
    prior_position: int | None = Field(default=None, ge=0)
    current_position: int | None = Field(default=None, ge=0)


class SectionDiff(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    section_id: Literal["1A", "7", "1C", "7A"]
    title: str = Field(min_length=1)
    changes: list[ChangeCandidate] = Field(default_factory=list)
    unchanged_count: int = Field(ge=0)
    warning: str | None = None
    warnings: list[str] = Field(default_factory=list)
    prior_confidence: float | None = Field(default=None, ge=0, le=1)
    current_confidence: float | None = Field(default=None, ge=0, le=1)


class RiskDiff(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    cik: str = Field(pattern=r"^\d{1,10}$")
    company_name: str = Field(min_length=1)
    prior_filing_date: date
    current_filing_date: date
    prior_accession_number: str = Field(min_length=1)
    current_accession_number: str = Field(min_length=1)
    prior_filing_url: AnyHttpUrl
    current_filing_url: AnyHttpUrl
    sections: list[SectionDiff] = Field(default_factory=list)


class ChangeExplanation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    change_id: str = Field(min_length=1)
    direction: Literal["new", "escalated", "softened", "removed", "reworded"]
    category: Literal[
        "regulatory",
        "supply_chain",
        "competition",
        "macro",
        "cyber",
        "legal",
        "financial",
        "operational",
        "technology",
        "other",
    ]
    headline: str = Field(min_length=1)
    what_changed: str = Field(min_length=1)
    why_it_matters: str = Field(min_length=1)
    current_quote: str = ""
    prior_quote: str = ""


class DiffAuditIssue(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    change_id: str = Field(min_length=1)
    check: Literal["quote", "number", "direction", "advisory"]
    severity: Literal["blocker", "major", "minor"]
    reason: str = Field(min_length=1)
    fix_instruction: str = Field(min_length=1)


class DiffAuditReport(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    passed: bool
    issues: list[DiffAuditIssue] = Field(default_factory=list)


class FilingSection(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    section_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    text: str = Field(min_length=1)
    confidence: float | None = Field(default=None, ge=0, le=1)
    warnings: list[str] = Field(default_factory=list)


class FilingRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    cik: str = Field(pattern=r"^\d{1,10}$")
    company_name: str = Field(min_length=1)
    form: str = Field(default="10-K", min_length=1)
    filing_date: date
    accession_number: str = Field(min_length=1)
    filing_url: AnyHttpUrl
    sections: list[FilingSection] = Field(default_factory=list)
