from datetime import date

from pydantic import BaseModel, ConfigDict, Field


class FinancialMetric(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1)
    value: float = Field(allow_inf_nan=False)
    unit: str = Field(min_length=1)
    period: str = Field(min_length=1)
    formula: str | None = None


class QuantReport(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    as_of: date | None = None
    metrics: list[FinancialMetric] = Field(default_factory=list)
    summary: str = ""


class MetricFlag(BaseModel):
    """A rule-based anomaly raised by calculators.detect_flags (no LLM)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    metric: str = Field(min_length=1)
    severity: str = Field(pattern=r"^(low|medium|high)$")
    message: str = Field(min_length=1)


class PeerBenchmark(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    metric: str = Field(min_length=1)
    company_value: float | None = None
    peer_median: float | None = None
    percentile: float | None = Field(default=None, ge=0, le=100)
    peers_used: list[str] = Field(default_factory=list)


class QuantSnapshot(BaseModel):
    """Everything the deterministic layer computed for one company."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    ticker: str
    company_name: str
    fiscal_years: list[str] = Field(default_factory=list)
    report: QuantReport
    display: dict[str, str] = Field(
        default_factory=dict,
        description="Metrics pre-formatted for prose, e.g. {'gross_margin': '45.2%'}.",
    )
    flags: list[MetricFlag] = Field(default_factory=list)
    peers: list[PeerBenchmark] = Field(default_factory=list)
    raw_financials: dict[str, dict[str, float | None]] = Field(default_factory=dict)
    sources: list[str] = Field(default_factory=list)
