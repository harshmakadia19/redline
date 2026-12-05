from __future__ import annotations

from dataclasses import dataclass

from ..agents.auditor_agent import AuditResult
from ..schemas.memo import AnalysisMemo
from ..storage.audit_store import AuditAttempt


@dataclass(frozen=True, slots=True)
class AnalysisSession:
    run_id: str
    memo: AnalysisMemo
    audit_result: AuditResult
    attempts: tuple[AuditAttempt, ...]

    @property
    def passed(self) -> bool:
        return self.audit_result.passed
