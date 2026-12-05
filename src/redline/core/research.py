"""ResearchPipeline: the blueprint's full 5-stage pipeline for one ticker.

    Stage 0  Deterministic data layer (no LLM)
             - two latest 10-Ks (Items 1, 1A, 7, 1C, 7A) via edgartools
             - 3-5 years of XBRL financials, Yahoo prices, Form 4 and 8-K data
             - every ratio computed in data/calculators.py
    Stage 1  Quant Agent      explains the verified metrics (never changes them)
    Stage 2  Filing Agent     cited findings from the latest 10-K
             Diff Agent       explains the deterministic Item 1A/7 redline,
                              checked by core/diff_verifier.py
    Stage 3  Analyst Agent    8-section research memo (+ optional news search)
    Stage 4  Auditor Agent    + NumberGuard (Python), looping back to Stage 3
                              until PASS or REDLINE_MAX_AUDIT_ATTEMPTS

This module never prints. Progress goes through a callback so the CLI (Phase 1)
and a future web API (Phase 2) can both use it.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import uuid4

from pydantic import BaseModel, Field

from ..agents import AnalystAgent, AskAgent, AuditorAgent, DiffAgent, FilingAgent, NewsAgent, QuantAgent
from ..agents.auditor_agent import AuditResult
from ..config import Settings
from ..data import calculators as calc
from ..data.base import MarketSnapshot
from ..data.edgar_provider import FETCHABLE_SECTIONS, EdgarToolsFilingProvider
from ..data.filing_cache import FilingCache, normalize_ticker
from ..data.financials import XbrlFinancialsProvider
from ..data.insiders import EightKEvent, InsiderProvider, InsiderSummary
from ..data.market_yf import YahooFinanceClient
from ..data.text_diff import DEFAULT_DIFF_SECTIONS, diff_filings
from ..schemas.filing import ChangeExplanation, DiffAuditReport, FilingRecord, FilingSection, RiskDiff
from ..schemas.memo import AnalysisMemo, MemoFinding
from ..schemas.quant import QuantSnapshot
from ..storage.audit_store import AuditStore
from .audit_loop import AuditLoop
from .number_guard import NumberGuard

Progress = Callable[[str], None]
_LOGGER = logging.getLogger(__name__)


def _quiet(_: str) -> None:
    pass


class AttemptSummary(BaseModel):
    attempt_number: int
    passed: bool
    summary: str
    issues: list[dict] = Field(default_factory=list)


class ResearchResult(BaseModel):
    """Everything one `analyze` run produced. Saved to SQLite and exported as JSON."""

    run_id: str
    ticker: str
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    company_name: str
    cik: str
    current_filing: dict[str, str]
    prior_filing: dict[str, str]
    snapshot: QuantSnapshot
    findings: list[MemoFinding] = Field(default_factory=list)
    risk_changes: list[ChangeExplanation] = Field(default_factory=list)
    risk_change_audit: DiffAuditReport | None = None
    diff_counts: dict[str, dict[str, int]] = Field(default_factory=dict)
    insiders: InsiderSummary | None = None
    eight_k: list[EightKEvent] = Field(default_factory=list)
    news_brief: str = ""
    memo: AnalysisMemo
    audit: AuditResult
    attempts: list[AttemptSummary] = Field(default_factory=list)
    llm_calls: list[dict] = Field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.audit.passed


def _filing_meta(filing: FilingRecord) -> dict[str, str]:
    return {
        "filing_date": str(filing.filing_date),
        "accession_number": filing.accession_number,
        "url": str(filing.filing_url),
    }


def trim_filing(filing: FilingRecord, max_chars: int) -> FilingRecord:
    """Shorten very long sections so prompts stay within free-tier token limits."""
    sections = [
        FilingSection(
            section_id=s.section_id,
            title=s.title,
            text=s.text if len(s.text) <= max_chars else s.text[:max_chars] + "\n[...truncated...]",
            confidence=s.confidence,
            warnings=s.warnings,
        )
        for s in filing.sections
    ]
    return filing.model_copy(update={"sections": sections})


def diff_counts(risk_diff: RiskDiff) -> dict[str, dict[str, int]]:
    return {
        f"Item {s.section_id}": {
            kind: sum(c.change_type == kind for c in s.changes)
            for kind in ("added", "removed", "modified", "moved")
        }
        | {"unchanged": s.unchanged_count}
        for s in risk_diff.sections
    }


class ResearchPipeline:
    def __init__(
        self,
        settings: Settings,
        *,
        filings,
        financials,
        market,
        insiders,
        store: AuditStore,
        filing_agent: FilingAgent,
        quant_agent: QuantAgent,
        analyst_agent: AnalystAgent,
        auditor_agent: AuditorAgent,
        diff_agent: DiffAgent,
        news_agent: NewsAgent | None = None,
        ask_agent: AskAgent | None = None,
        cache: FilingCache | None = None,
    ) -> None:
        self.settings = settings
        self.filings = filings
        self.financials = financials
        self.market = market
        self.insiders = insiders
        self.store = store
        self.filing_agent = filing_agent
        self.quant_agent = quant_agent
        self.analyst_agent = analyst_agent
        self.auditor_agent = auditor_agent
        self.diff_agent = diff_agent
        self.news_agent = news_agent
        self.ask_agent = ask_agent
        self.cache = cache

    @classmethod
    def from_settings(cls, settings: Settings) -> ResearchPipeline:
        email = settings.sec_identity_email
        if not email or "your-email" in email.lower() or "example.com" in email.lower():
            raise ValueError("Set SEC_IDENTITY_EMAIL in .env to your real contact email")
        if not settings.gemini_api_key:
            raise ValueError(
                "Set GEMINI_API_KEY in .env (free key: https://aistudio.google.com/apikey)"
            )
        return cls(
            settings,
            filings=EdgarToolsFilingProvider(email, settings.data_dir),
            financials=XbrlFinancialsProvider(email, settings.data_dir, years=settings.history_years),
            market=YahooFinanceClient(),
            insiders=InsiderProvider(email, settings.data_dir),
            store=AuditStore(settings.db_path),
            filing_agent=FilingAgent(settings),
            quant_agent=QuantAgent(settings),
            analyst_agent=AnalystAgent(settings),
            auditor_agent=AuditorAgent(settings),
            diff_agent=DiffAgent(settings),
            news_agent=NewsAgent(settings) if settings.use_search_grounding else None,
            ask_agent=AskAgent(settings),
            cache=FilingCache(settings.data_dir),
        )

    # ------------------------------------------------------------------
    # Stage 0 helpers (no LLM)
    # ------------------------------------------------------------------
    def _market(self, ticker: str) -> MarketSnapshot | None:
        try:
            return self.market.snapshot(ticker)
        except Exception as exc:
            _LOGGER.warning(
                "Market data unavailable for %s; market-based metrics may be missing: %s",
                ticker,
                exc,
            )
            return None  # valuation and risk metrics show n/a; filing metrics still work

    def build_snapshot(
        self, ticker: str, peers: list[str] | None = None, progress: Progress = _quiet
    ) -> QuantSnapshot:
        ticker = normalize_ticker(ticker)
        progress(f"Loading XBRL financials for {ticker}")
        fin = self.financials.load(ticker)
        market = self._market(ticker)
        metrics = calc.compute_all_metrics(fin.table, market, self.settings.risk_free_rate)

        peer_list = peers if peers is not None else self.market.peers(ticker)
        peer_metrics: dict[str, dict] = {}
        for peer in peer_list[:5]:
            progress(f"Loading peer {peer}")
            try:
                peer_fin = self.financials.load(peer)
                peer_metrics[peer] = calc.compute_all_metrics(
                    peer_fin.table, self._market(peer), self.settings.risk_free_rate
                )
            except Exception as exc:
                _LOGGER.warning("Skipping peer metrics for %s: %s", peer, exc)
                continue  # e.g. foreign filers with no 10-K XBRL

        years = [str(d) for d in fin.table.index]
        return QuantSnapshot(
            ticker=ticker,
            company_name=fin.company_name,
            fiscal_years=years,
            report=calc.metrics_to_report(metrics, period=f"FY ending {years[-1]}"),
            display=calc.format_all(metrics),
            flags=calc.detect_flags(metrics),
            peers=calc.benchmark_against_peers(metrics, peer_metrics) if peer_metrics else [],
            raw_financials=fin.as_dict(),
            sources=fin.sources + (["Yahoo Finance (price, shares, 1y daily closes)"] if market else []),
        )

    def _latest_pair(self, ticker: str) -> tuple[FilingRecord, FilingRecord]:
        prior, current = self.filings.latest_two_10ks(ticker, section_ids=FETCHABLE_SECTIONS)
        if self.cache is not None:
            self.cache.store_latest_pair(ticker, prior, current)  # enables `diff --raw` later
        return prior, current

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------
    def research(
        self, ticker: str, peers: list[str] | None = None, progress: Progress = _quiet
    ) -> ResearchResult:
        ticker = normalize_ticker(ticker)
        max_chars = self.settings.max_section_chars

        progress(f"Stage 0: downloading the two latest 10-K filings for {ticker}")
        prior, current = self._latest_pair(ticker)
        snapshot = self.build_snapshot(ticker, peers, progress)

        insiders, eight_k = None, []
        try:
            progress("Stage 0: Form 4 insider trades and 8-K events")
            insiders = self.insiders.insider_summary(ticker)
            eight_k = self.insiders.eight_k_events(ticker)
        except Exception as exc:
            _LOGGER.warning("Optional Form 4/8-K data unavailable for %s: %s", ticker, exc)

        progress("Stage 1: Quant Agent")
        snapshot.report = self.quant_agent.summarize(snapshot.report)

        progress("Stage 2: Filing Agent")
        current_trimmed = trim_filing(current, max_chars)
        findings = self.filing_agent.analyze(current_trimmed)

        progress("Stage 2: redlining Items 1A and 7 against last year")
        risk_diff = diff_filings(prior, current, section_ids=DEFAULT_DIFF_SECTIONS)
        explanations, diff_report = self.diff_agent.explain(risk_diff, per_section=6)
        failed = {i.change_id for i in diff_report.issues}
        verified_changes = [e for e in explanations if e.change_id not in failed]

        news = ""
        if self.news_agent is not None:
            progress("Stage 3: news since the filing (Google Search)")
            news = self.news_agent.brief(snapshot.company_name, ticker, str(current.filing_date))

        progress("Stage 3: Analyst Agent drafting the memo")
        insider_text = ""
        if insiders is not None:
            insider_text = (
                f"Insider buys ${insiders.value_bought:,.0f}, sells ${insiders.value_sold:,.0f}"
            )
        context = {
            "company": snapshot.company_name,
            "ticker": ticker,
            "fiscal_years": snapshot.fiscal_years,
            "quant": {
                "display": {k: v for k, v in snapshot.display.items() if v != "n/a"},
                "flags": [f.model_dump() for f in snapshot.flags],
                "peers": [p.model_dump() for p in snapshot.peers],
                "quant_agent_summary": snapshot.report.summary,
            },
            "filing_findings": [f.model_dump() for f in findings],
            "risk_factor_changes": [e.model_dump() for e in verified_changes],
            "insiders": insiders.model_dump(exclude={"trades"}) if insiders else None,
            "insider_values_display": insider_text,
            "recent_8k": [e.model_dump() for e in eight_k],
            "news_brief": news or "(none)",
        }
        memo = self.analyst_agent.write_research_memo(current_trimmed, context, findings, snapshot.report)

        progress("Stage 4: Compliance Auditor")
        run_id = str(uuid4())
        loop = AuditLoop(
            self.analyst_agent,
            self.auditor_agent,
            self.store,
            max_attempts=self.settings.max_audit_attempts,
        )
        loop.guard = NumberGuard(snapshot, [prior, current], extra_text=insider_text)
        session = loop.run(run_id, current_trimmed, memo, snapshot.report)

        calls: list[dict] = []
        for agent in (self.quant_agent, self.filing_agent, self.diff_agent, self.news_agent,
                      self.analyst_agent, self.auditor_agent):
            calls += getattr(agent, "calls", []) if agent is not None else []

        result = ResearchResult(
            run_id=run_id,
            ticker=ticker,
            company_name=snapshot.company_name,
            cik=current.cik,
            current_filing=_filing_meta(current),
            prior_filing=_filing_meta(prior),
            snapshot=snapshot,
            findings=findings,
            risk_changes=verified_changes,
            risk_change_audit=diff_report,
            diff_counts=diff_counts(risk_diff),
            insiders=insiders,
            eight_k=eight_k,
            news_brief=news,
            memo=session.memo,
            audit=session.audit_result,
            attempts=[
                AttemptSummary(
                    attempt_number=a.attempt_number,
                    passed=a.audit_result.passed,
                    summary=a.audit_result.summary,
                    issues=[i.model_dump() for i in a.audit_result.issues],
                )
                for a in session.attempts
            ],
            llm_calls=calls,
        )
        self.store.save_run(run_id, ticker, result.passed, result.model_dump_json())
        return result

    def diff(
        self, ticker: str, sections=DEFAULT_DIFF_SECTIONS, explain: bool = True, progress: Progress = _quiet
    ) -> tuple[RiskDiff, list[ChangeExplanation], DiffAuditReport | None]:
        progress(f"Downloading the two latest 10-Ks for {ticker.upper()}")
        prior, current = self._latest_pair(normalize_ticker(ticker))
        risk_diff = diff_filings(prior, current, section_ids=sections)
        if not explain:
            return risk_diff, [], None
        progress("Diff Agent explaining the top changes")
        explanations, report = self.diff_agent.explain(risk_diff, per_section=6)
        return risk_diff, explanations, report

    def insider(self, ticker: str) -> tuple[InsiderSummary, list[EightKEvent]]:
        ticker = normalize_ticker(ticker)
        return self.insiders.insider_summary(ticker), self.insiders.eight_k_events(ticker)

    def compare(self, first: str, second: str, progress: Progress = _quiet) -> list[QuantSnapshot]:
        return [self.build_snapshot(t, peers=[], progress=progress) for t in (first, second)]

    def ask(self, result: ResearchResult, question: str):
        if self.ask_agent is None:
            raise RuntimeError("Set GEMINI_API_KEY to use ask")
        context = {
            "quant": {"display": result.snapshot.display, "flags": [f.model_dump() for f in result.snapshot.flags]},
            "findings": [f.model_dump() for f in result.findings],
            "risk_factor_changes": [e.model_dump() for e in result.risk_changes],
            "insiders": result.insiders.model_dump(exclude={"trades"}) if result.insiders else None,
            "memo": result.memo.model_dump(exclude={"quantitative_analysis"}),
        }
        return self.ask_agent.ask(question, json.loads(json.dumps(context, default=str)))
