import json

from pydantic import BaseModel, ConfigDict, Field

from ..schemas.quant import QuantReport
from .base import GeminiAgent


class _QuantSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1)


class QuantAgent(GeminiAgent):
    agent_key = "quant"
    def summarize(self, report: QuantReport) -> QuantReport:
        metrics = report.model_dump(mode="json", exclude={"summary"})
        response = self._generate(
            "Explain the supplied deterministic financial metrics in concise, "
            "neutral language. Treat the values and formulas as fixed input: do "
            "not recalculate, alter, or add metrics. State when the data is "
            "insufficient for a conclusion and do not provide investment advice.\n\n"
            f"Metrics:\n{json.dumps(metrics, ensure_ascii=True)}",
            _QuantSummary,
        )
        summary = _QuantSummary.model_validate(response).summary
        return QuantReport(
            as_of=report.as_of,
            metrics=report.metrics,
            summary=summary,
        )
