from __future__ import annotations

import json

import pytest

from redline.agents.auditor_agent import AuditResult
from redline.config import Settings
from redline.core.session import AnalysisSession
from redline.interfaces import cli
from redline.schemas import AnalysisMemo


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
