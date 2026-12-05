from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from redline.agents import AnalystAgent, AuditorAgent, FilingAgent, QuantAgent
from redline.agents.base import AgentResponseError
from redline.agents.auditor_agent import AuditResult
from redline.config import Settings
from redline.schemas import FinancialMetric, QuantReport


_FINDING = {
    "category": "disclosure",
    "title": "Risk wording",
    "severity": "medium",
    "description": "The risk language is broad.",
    "evidence": "The company is exposed to market risk.",
    "source_section": "1A",
    "recommendation": "Add specific information.",
}


class FakeModels:
    def __init__(self, responses: list[object]) -> None:
        self._responses = iter(responses)
        self.calls: list[dict[str, object]] = []

    def generate_content(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        response = next(self._responses)
        if isinstance(response, str):
            return SimpleNamespace(parsed=None, text=response)
        return SimpleNamespace(parsed=response, text=None)


class FakeClient:
    def __init__(self, *responses: object) -> None:
        self.models = FakeModels(list(responses))


def test_filing_agent_returns_structured_findings(
    settings,
    filing,
) -> None:
    client = FakeClient({"findings": [_FINDING]})

    findings = FilingAgent(settings, client=client).analyze(filing)

    assert len(findings) == 1
    assert findings[0].source_section == "1A"
    assert client.models.calls[0]["model"] == "test-model"
    assert client.models.calls[0]["config"]["response_mime_type"] == "application/json"


def test_filing_agent_rejects_filings_without_sections(
    settings,
    filing,
) -> None:
    with pytest.raises(ValueError, match="must contain sections"):
        FilingAgent(settings, client=FakeClient()).analyze(
            filing.model_copy(update={"sections": []})
        )


def test_quant_agent_changes_only_report_summary(settings) -> None:
    report = QuantReport(
        metrics=[
            FinancialMetric(
                name="net_margin",
                value=0.1,
                unit="ratio",
                period="FY2026",
                formula="net_income / revenue",
            )
        ]
    )

    result = QuantAgent(
        settings,
        client=FakeClient({"summary": "Net margin was 10%."}),
    ).summarize(report)

    assert result.metrics == report.metrics
    assert result.summary == "Net margin was 10%."


def test_analyst_agent_preserves_filing_metadata_and_audit_feedback(
    settings,
    filing,
) -> None:
    client = FakeClient(
        {"executive_summary": "Review required.", "findings": [_FINDING]},
        {"executive_summary": "Revised review.", "findings": [_FINDING]},
    )
    analyst = AnalystAgent(settings, client=client)
    memo = analyst.write_memo(filing, [])
    audit = AuditResult(
        passed=False,
        summary="Provide clearer evidence.",
        issues=[
            {
                "severity": "medium",
                "issue": "Evidence needs detail.",
                "evidence": "Risk section.",
                "recommendation": "Clarify the supporting evidence.",
            }
        ],
    )

    revised = analyst.revise_memo(memo, audit, filing)

    assert revised.company_name == filing.company_name
    assert revised.filing_accession_number == filing.accession_number
    assert revised.executive_summary == "Revised review."
    assert "Evidence needs detail." in client.models.calls[1]["contents"]


def test_auditor_agent_returns_audit_result(settings, filing) -> None:
    memo = AnalystAgent(
        settings,
        client=FakeClient({"executive_summary": "Review.", "findings": []}),
    ).write_memo(filing, [])
    client = FakeClient(
        {
            "passed": False,
            "summary": "A claim needs support.",
            "issues": [
                {
                    "severity": "high",
                    "finding_title": "Revenue claim",
                    "issue": "Claim is unsupported.",
                    "evidence": "No matching filing evidence.",
                    "recommendation": "Remove the claim.",
                }
            ],
        }
    )

    result = AuditorAgent(settings, client=client).audit(memo, filing)

    assert not result.passed
    assert result.issues[0].severity == "high"


def test_invalid_gemini_json_raises_agent_response_error(settings) -> None:
    class Output(BaseModel):
        value: str

    agent = QuantAgent(
        settings,
        client=FakeClient("not valid JSON"),
    )

    with pytest.raises(AgentResponseError, match="does not match"):
        agent._generate("prompt", Output)


def test_gemini_agent_defaults_model_and_requires_api_key() -> None:
    from redline.config import DEFAULT_GEMINI_MODEL

    agent = QuantAgent(Settings.from_env({}), client=FakeClient())
    assert agent._model == DEFAULT_GEMINI_MODEL

    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        QuantAgent(Settings.from_env({"GEMINI_MODEL": "test-model"}))
