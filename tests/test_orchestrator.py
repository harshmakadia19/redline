from redline.agents.auditor_agent import AuditResult
from redline.core import RedlineOrchestrator
from redline.schemas import AnalysisMemo
from redline.storage import AuditStore


class FakeFilingAgent:
    def analyze(self, filing):
        return []


class FakeQuantAgent:
    def summarize(self, report):
        return report


class FakeAnalystAgent:
    def __init__(self) -> None:
        self.revision_count = 0

    def write_memo(self, filing, findings, quantitative_analysis):
        return AnalysisMemo(
            company_name=filing.company_name,
            filing_accession_number=filing.accession_number,
            executive_summary="Initial memo.",
            quantitative_analysis=quantitative_analysis,
        )

    def revise_memo(self, memo, audit_result, filing):
        self.revision_count += 1
        return memo.model_copy(update={"executive_summary": "Revised memo."})


class PassAfterRevisionAuditor:
    def audit(self, memo, filing, quantitative_analysis):
        passed = memo.executive_summary == "Revised memo."
        return AuditResult(
            passed=passed,
            summary="Review complete.",
            issues=(
                []
                if passed
                else [
                    {
                        "severity": "medium",
                        "issue": "Revise the memo.",
                        "evidence": "Source evidence.",
                        "recommendation": "Clarify.",
                    }
                ]
            ),
        )


class AlwaysFailAuditor:
    def audit(self, memo, filing, quantitative_analysis):
        return AuditResult(
            passed=False,
            summary="Review failed.",
            issues=[
                {
                    "severity": "high",
                    "issue": "Evidence is insufficient.",
                    "evidence": "Source evidence.",
                    "recommendation": "Remove the unsupported claim.",
                }
            ],
        )


def _orchestrator(settings, store, analyst, auditor, max_attempts=3):
    return RedlineOrchestrator(
        settings,
        audit_store=store,
        filing_agent=FakeFilingAgent(),
        quant_agent=FakeQuantAgent(),
        analyst_agent=analyst,
        auditor_agent=auditor,
        max_audit_attempts=max_attempts,
    )


def test_orchestrator_revises_and_stores_each_audit_attempt(
    settings,
    filing,
    temp_dir,
) -> None:
    store = AuditStore(temp_dir / "audit.sqlite3")
    analyst = FakeAnalystAgent()

    session = _orchestrator(
        settings,
        store,
        analyst,
        PassAfterRevisionAuditor(),
    ).analyze(filing)

    assert session.passed
    assert len(session.attempts) == 2
    assert analyst.revision_count == 1
    assert [attempt.audit_result.passed for attempt in store.get_attempts(session.run_id)] == [
        False,
        True,
    ]


def test_orchestrator_returns_failed_session_after_max_attempts(
    settings,
    filing,
    temp_dir,
) -> None:
    store = AuditStore(temp_dir / "audit.sqlite3")
    analyst = FakeAnalystAgent()

    session = _orchestrator(
        settings,
        store,
        analyst,
        AlwaysFailAuditor(),
        max_attempts=3,
    ).analyze(filing)

    assert not session.passed
    assert len(session.attempts) == 3
    assert analyst.revision_count == 2
    assert len(store.get_attempts(session.run_id)) == 3


def test_orchestrator_rejects_nonpositive_attempt_limit(settings) -> None:
    try:
        _orchestrator(
            settings,
            None,
            FakeAnalystAgent(),
            AlwaysFailAuditor(),
            max_attempts=0,
        )
    except ValueError as exc:
        assert "max_audit_attempts" in str(exc)
    else:
        raise AssertionError("Invalid attempt limit was accepted")
