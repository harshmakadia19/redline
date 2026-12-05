import json

from pydantic import BaseModel, ConfigDict, Field

from ..schemas.filing import FilingRecord
from ..schemas.memo import AnalysisMemo, MemoFinding
from ..schemas.quant import QuantReport
from .base import GeminiAgent


class _AnalystDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    executive_summary: str = Field(min_length=1)
    findings: list[MemoFinding] = Field(default_factory=list)


class AnalystAgent(GeminiAgent):
    def write_memo(
        self,
        filing: FilingRecord,
        findings: list[MemoFinding],
        quantitative_analysis: QuantReport | None = None,
    ) -> AnalysisMemo:
        source_data = {
            "filing": {
                "company_name": filing.company_name,
                "accession_number": filing.accession_number,
                "sections": [
                    section.model_dump() for section in filing.sections
                ],
            },
            "findings": [finding.model_dump() for finding in findings],
            "quantitative_analysis": (
                quantitative_analysis.model_dump(mode="json")
                if quantitative_analysis is not None
                else None
            ),
        }
        draft = _AnalystDraft.model_validate(
            self._generate(
                "Write a concise, neutral compliance-analysis memo using only the "
                "supplied filing evidence, findings, and quantitative analysis. "
                "Do not introduce unsupported claims or investment advice. "
                "Preserve the provided finding evidence and source sections.\n\n"
                f"Source data:\n{json.dumps(source_data, ensure_ascii=True)}",
                _AnalystDraft,
            )
        )
        return AnalysisMemo(
            company_name=filing.company_name,
            filing_accession_number=filing.accession_number,
            executive_summary=draft.executive_summary,
            findings=draft.findings,
            quantitative_analysis=quantitative_analysis,
        )
