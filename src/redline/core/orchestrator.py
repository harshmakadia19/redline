from uuid import uuid4

from ..agents.analyst_agent import AnalystAgent
from ..agents.auditor_agent import AuditorAgent
from ..agents.filing_agent import FilingAgent
from ..agents.quant_agent import QuantAgent
from ..config import Settings
from ..schemas.filing import FilingRecord
from ..schemas.quant import QuantReport
from ..storage.audit_store import AuditStore
from .audit_loop import AuditLoop
from .session import AnalysisSession


class RedlineOrchestrator:
    def __init__(
        self,
        settings: Settings,
        *,
        audit_store: AuditStore | None = None,
        filing_agent: FilingAgent | None = None,
        quant_agent: QuantAgent | None = None,
        analyst_agent: AnalystAgent | None = None,
        auditor_agent: AuditorAgent | None = None,
        max_audit_attempts: int = 3,
    ) -> None:
        if max_audit_attempts < 1:
            raise ValueError("max_audit_attempts must be at least one")

        self._filing_agent = (
            filing_agent if filing_agent is not None else FilingAgent(settings)
        )
        self._quant_agent = (
            quant_agent if quant_agent is not None else QuantAgent(settings)
        )
        self._analyst_agent = (
            analyst_agent if analyst_agent is not None else AnalystAgent(settings)
        )
        self._auditor_agent = (
            auditor_agent if auditor_agent is not None else AuditorAgent(settings)
        )
        self._audit_store = (
            audit_store if audit_store is not None else AuditStore(settings.db_path)
        )
        self._audit_loop = AuditLoop(
            self._analyst_agent,
            self._auditor_agent,
            self._audit_store,
            max_attempts=max_audit_attempts,
        )

    def analyze(
        self,
        filing: FilingRecord,
        quantitative_analysis: QuantReport | None = None,
    ) -> AnalysisSession:
        findings = self._filing_agent.analyze(filing)
        if quantitative_analysis is not None:
            quantitative_analysis = self._quant_agent.summarize(
                quantitative_analysis
            )
        memo = self._analyst_agent.write_memo(
            filing,
            findings,
            quantitative_analysis,
        )
        return self._audit_loop.run(
            str(uuid4()),
            filing,
            memo,
            quantitative_analysis,
        )
