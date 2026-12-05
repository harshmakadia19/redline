from __future__ import annotations

import json
from datetime import date

import pytest

from redline.agents.auditor_agent import AuditResult
from redline.config import Settings
from redline.core.session import AnalysisSession
from redline.data.filing_cache import FilingCache
from redline.interfaces import cli
from redline.schemas import AnalysisMemo, FilingSection


def test_top_level_help_lists_commands_without_starting_workflows(capsys, monkeypatch) -> None:
    monkeypatch.setattr(
        cli,
        "_run_analyze",
        lambda *_: pytest.fail("help must not start the CIK workflow"),
    )
    monkeypatch.setattr(
        cli,
        "_run_desk_command",
        lambda *_: pytest.fail("help must not start the research desk"),
    )

    assert cli.main(["--help"]) == 0
    output = capsys.readouterr().out
    for command in (
        "redline analyze TICKER",
        "redline diff TICKER",
        "redline peers TICKER",
        "redline insider TICKER",
        "redline compare TICKER TICKER",
        "redline check",
        "ask QUESTION",
        "audit",
        "export",
    ):
        assert command in output

    assert cli.main(["help"]) == 0
    assert "One-shot commands:" in capsys.readouterr().out


def test_cli_prints_summary_and_writes_json(
    monkeypatch,
    settings,
    filing,
    temp_dir,
    capsys,
) -> None:
    session = AnalysisSession(
        run_id="run-1",
        memo=AnalysisMemo(
            company_name=filing.company_name,
            filing_accession_number=filing.accession_number,
            executive_summary="Review completed.",
        ),
        audit_result=AuditResult(passed=True, summary="Passed."),
        attempts=(),
    )

    class FakeSecClient:
        def __init__(self, user_agent: str) -> None:
            assert user_agent == settings.sec_user_agent

        def latest_10k(self, cik: str):
            assert cik == filing.cik
            return filing

    class FakeOrchestrator:
        def __init__(self, actual_settings, *, max_audit_attempts: int) -> None:
            assert actual_settings is settings
            assert max_audit_attempts == 3

        def analyze(self, actual_filing):
            assert actual_filing is filing
            return session

    monkeypatch.setattr(
        cli.Settings,
        "from_env",
        classmethod(lambda cls: settings),
    )
    monkeypatch.setattr(cli, "SecEdgarClient", FakeSecClient)
    monkeypatch.setattr(cli, "RedlineOrchestrator", FakeOrchestrator)
    output = temp_dir / "result.json"

    status = cli.main([filing.cik, "--output", str(output)])

    assert status == 0
    assert "Audit: PASSED" in capsys.readouterr().out
    assert json.loads(output.read_text(encoding="utf-8"))["passed"] is True


def test_cli_rejects_nonpositive_audit_limit(capsys) -> None:
    with pytest.raises(SystemExit) as exc_info:
        cli.main(["123456", "--max-audit-attempts", "0"])

    assert exc_info.value.code == 2
    assert "must be at least one" in capsys.readouterr().err


def test_cli_requires_sec_user_agent(monkeypatch, capsys) -> None:
    settings_without_sec = Settings.from_env({})

    class SettingsWithoutSec:
        @classmethod
        def from_env(cls):
            return settings_without_sec

    monkeypatch.setattr(cli, "Settings", SettingsWithoutSec)

    with pytest.raises(SystemExit) as exc_info:
        cli.main(["123456"])

    assert exc_info.value.code == 2
    assert "SEC_USER_AGENT" in capsys.readouterr().err


def test_cli_raw_diff_reads_cache_without_sec_or_gemini_configuration(
    monkeypatch,
    settings,
    filing,
    temp_dir,
    capsys,
) -> None:
    prior = filing.model_copy(
        update={
            "filing_date": date(2025, 3, 1),
            "accession_number": "0000123456-25-000001",
        }
    )
    current_sections = [
        FilingSection(
            section_id=section.section_id,
            title=section.title,
            text=(
                "The company has increased exposure to market risk."
                if section.section_id == "1A"
                else section.text
            ),
        )
        for section in filing.sections
    ]
    current = filing.model_copy(update={"sections": current_sections})
    local_settings = Settings.from_env(
        {"REDLINE_DATA_DIR": str(temp_dir / "redline-data")}
    )
    FilingCache(local_settings.data_dir).store_latest_pair("AAPL", prior, current)

    monkeypatch.setattr(
        cli.Settings,
        "from_env",
        classmethod(lambda cls: local_settings),
    )
    monkeypatch.setattr(
        cli,
        "EdgarToolsFilingProvider",
        lambda *args, **kwargs: pytest.fail("raw diff must not fetch SEC filings"),
    )

    status = cli.main(["diff", "AAPL", "--raw", "--section", "1A"])

    output = capsys.readouterr().out
    assert status == 0
    assert "Mode: cached deterministic diff" in output
    assert "prior:   The company is exposed to market risk." in output
    assert "current: The company has increased exposure to market risk." in output


def test_cli_raw_diff_requires_cached_pair(monkeypatch, settings, capsys) -> None:
    monkeypatch.setattr(
        cli.Settings,
        "from_env",
        classmethod(lambda cls: settings),
    )

    with pytest.raises(SystemExit) as exc_info:
        cli.main(["diff", "AAPL", "--raw"])

    assert exc_info.value.code == 2
    assert "No cached 10-K pair" in capsys.readouterr().err


def test_cli_fresh_diff_requires_sec_identity_before_network_access(
    monkeypatch,
    settings,
    capsys,
) -> None:
    settings_without_identity = Settings.from_env(
        {"REDLINE_DATA_DIR": ".redline/data"}
    )
    monkeypatch.setattr(
        cli.Settings,
        "from_env",
        classmethod(lambda cls: settings_without_identity),
    )
    monkeypatch.setattr(
        cli,
        "EdgarToolsFilingProvider",
        lambda *args, **kwargs: pytest.fail("missing identity must block SEC access"),
    )

    with pytest.raises(SystemExit) as exc_info:
        cli.main(["diff", "AAPL"])

    assert exc_info.value.code == 2
    assert "SEC_IDENTITY_EMAIL" in capsys.readouterr().err
