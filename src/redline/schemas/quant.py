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
