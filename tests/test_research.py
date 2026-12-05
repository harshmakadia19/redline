"""End-to-end 5-stage pipeline with fake SEC, Yahoo and Gemini (no network)."""

from __future__ import annotations

import json

import pytest

from redline.agents import AnalystAgent, AskAgent, AuditorAgent, DiffAgent, FilingAgent, NewsAgent, QuantAgent
from redline.config import Settings
from redline.core.export import export_result
from redline.core.research import ResearchPipeline
from redline.schemas import ChangeExplanation, DiffAuditIssue, DiffAuditReport
from redline.storage import AuditStore
from research_fakes import (
    FakeFilings, FakeFinancials, FakeGeminiClient, FakeGeminiModels, FakeInsiders, FakeMarket, memo_answer,
)


def make_pipeline(temp_dir, memos, audit_pass=True, attempts=3):
    settings = Settings.from_env({
        "GEMINI_API_KEY": "test-key",
        "REDLINE_DB_PATH": str(temp_dir / "audit.sqlite3"),
        "REDLINE_MAX_AUDIT_ATTEMPTS": str(attempts),
    })
    models = FakeGeminiModels(memos, audit_pass)
    client = FakeGeminiClient(models)
    agents = {name: cls(settings, client=client) for name, cls in {
        "filing_agent": FilingAgent, "quant_agent": QuantAgent, "analyst_agent": AnalystAgent,
        "auditor_agent": AuditorAgent, "diff_agent": DiffAgent, "news_agent": NewsAgent,
        "ask_agent": AskAgent}.items()}
    pipeline = ResearchPipeline(
        settings, filings=FakeFilings(), financials=FakeFinancials(), market=FakeMarket(),
        insiders=FakeInsiders(), store=AuditStore(settings.db_path), **agents,
    )
    return pipeline, models, settings


def test_full_pipeline_passes_and_is_saved(temp_dir):
    pipeline, models, settings = make_pipeline(temp_dir, [memo_answer()])
    steps: list[str] = []
    result = pipeline.research("test", progress=steps.append)

    assert result.passed and len(result.attempts) == 1
    assert result.snapshot.display["gross_margin"] == "40.0%"
    assert result.snapshot.report.summary.startswith("Margins steady")
    assert result.findings[0].title == "Export controls"
    assert {e.direction for e in result.risk_changes} == {"new", "removed"}
    assert result.risk_change_audit.passed
    assert result.insiders.sell_transactions == 3
    assert any(p.peers_used == ["PEER1", "PEER2"] for p in result.snapshot.peers)
    assert any(s.startswith("Stage 4") for s in steps)

    # Every agent used its own free-tier model from config.
    used = {c["model"] for c in models.calls}
    assert {"gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"} <= used

    # The run is stored in SQLite (the database configured in .env).
    runs = AuditStore(settings.db_path).list_runs()
    assert runs[0][1] == "TEST" and runs[0][3] is True
    stored = json.loads(AuditStore(settings.db_path).load_run(result.run_id))
    assert stored["memo"]["overview"].startswith("Data center")


def test_planted_number_is_caught_and_revised(temp_dir):
    pipeline, models, _ = make_pipeline(temp_dir, [memo_answer("61.3%"), memo_answer("40.0%")])
    result = pipeline.research("TEST")

    assert [a.passed for a in result.attempts] == [False, True]
    assert "61.3%" in result.attempts[0].issues[0]["issue"]
    assert "40.0%" in result.memo.financial_health
    revision_prompt = [c["contents"] for c in models.calls
                       if (c["config"].get("response_json_schema") or {}).get("title") == "_ResearchDraft"][1]
    assert "REJECTED" in revision_prompt and "61.3%" in revision_prompt


def test_unverified_diff_explanations_are_not_used_as_research_evidence(temp_dir):
    pipeline, models, _ = make_pipeline(temp_dir, [memo_answer()])

    def unverified_explanation(risk_diff, *, per_section=8):
        candidate = risk_diff.sections[0].changes[0]
        explanation = ChangeExplanation(
            change_id=candidate.change_id,
            direction="new",
            category="other",
            headline="Unverified explanation",
            what_changed="A disclosure changed.",
            why_it_matters="It may affect the company.",
            prior_quote="",
            current_quote=candidate.current_text,
        )
        report = DiffAuditReport(
            passed=False,
            issues=[
                DiffAuditIssue(
                    change_id=candidate.change_id,
                    check="direction",
                    severity="major",
                    reason="The direction does not match the candidate.",
                    fix_instruction="Use a direction supported by the change.",
                )
            ],
        )
        return [explanation], report

    pipeline.diff_agent.explain = unverified_explanation

    result = pipeline.research("TEST")

    assert result.risk_changes == []
    draft_prompt = next(
        call["contents"]
        for call in models.calls
        if (call["config"].get("response_json_schema") or {}).get("title")
        == "_ResearchDraft"
    )
    assert "Unverified explanation" not in draft_prompt


def test_news_numbers_are_not_treated_as_verified_memo_evidence(temp_dir):
    pipeline, _, _ = make_pipeline(temp_dir, [memo_answer("73.2%")])
    pipeline.news_agent.brief = lambda *args: "News says revenue rose 73.2%."

    result = pipeline.research("TEST")

    assert not result.passed
    assert any("73.2%" in issue["issue"] for issue in result.attempts[0].issues)


def test_loop_stops_at_attempt_limit(temp_dir):
    pipeline, _, _ = make_pipeline(temp_dir, [memo_answer("61.3%")], attempts=3)
    result = pipeline.research("TEST")
    assert not result.passed and len(result.attempts) == 3


def test_ask_and_export(temp_dir):
    pipeline, _, settings = make_pipeline(temp_dir, [memo_answer()])
    result = pipeline.research("TEST")
    answer = pipeline.ask(result, "What is the gross margin?")
    assert "40.0%" in answer.answer

    md, js = export_result(result, temp_dir / "exports")
    text = md.read_text()
    assert "Redline Research Memo: TEST Corp (TEST)" in text and "Bull Case" in text
    assert "not investment advice" in text
    assert json.loads(js.read_text())["run_id"] == result.run_id


def test_from_settings_rejects_placeholder_email():
    with pytest.raises(ValueError, match="SEC_IDENTITY_EMAIL"):
        ResearchPipeline.from_settings(Settings.from_env({
            "GEMINI_API_KEY": "k", "SEC_IDENTITY_EMAIL": "your-email@example.com"}))
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        ResearchPipeline.from_settings(Settings.from_env({"SEC_IDENTITY_EMAIL": "me@uncc.edu"}))
