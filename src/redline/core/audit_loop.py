from ..agents.analyst_agent import AnalystAgent
from ..agents.auditor_agent import AuditorAgent, AuditResult
from ..schemas.filing import FilingRecord
from ..schemas.memo import AnalysisMemo
from ..schemas.quant import QuantReport
from ..storage.audit_store import AuditStore
from .session import AnalysisSession


class AuditLoop:
    def __init__(
        self,
        analyst: AnalystAgent,
        auditor: AuditorAgent,
        store: AuditStore,
        *,
        max_attempts: int = 3,
    ) -> None:
        # Optional deterministic check (core/number_guard.py) run alongside the LLM auditor.
        self.guard = None
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least one")
        self._analyst = analyst
        self._auditor = auditor
        self._store = store
        self._max_attempts = max_attempts

    def run(
        self,
        run_id: str,
        filing: FilingRecord,
        memo: AnalysisMemo,
        quantitative_analysis: QuantReport | None = None,
    ) -> AnalysisSession:
        attempts = []
        current_memo = memo
        if quantitative_analysis is None:
            quantitative_analysis = memo.quantitative_analysis

        for attempt_number in range(1, self._max_attempts + 1):
            audit_result = self._auditor.audit(
                current_memo,
                filing,
                quantitative_analysis,
            )
            if self.guard is not None:
                audit_result = _merge_guard(audit_result, self.guard(current_memo))
            attempt = self._store.save_attempt(
                run_id,
                attempt_number,
                current_memo,
                audit_result,
            )
            attempts.append(attempt)

            if audit_result.passed or attempt_number == self._max_attempts:
                return AnalysisSession(
                    run_id=run_id,
                    memo=current_memo,
                    audit_result=audit_result,
                    attempts=tuple(attempts),
                )

            current_memo = self._analyst.revise_memo(
                current_memo,
                audit_result,
                filing,
            )

        raise RuntimeError("Audit loop exited without producing a result")


def _merge_guard(result: AuditResult, issues: list) -> AuditResult:
    """Deterministic issues always win: any of them turns a PASS into a FAIL."""
    if not issues:
        return result
    return AuditResult(
        passed=False,
        summary=result.summary
        + f" Automated checks found {len(issues)} unverified number(s) or advice phrase(s).",
        issues=list(issues) + list(result.issues),
    )
