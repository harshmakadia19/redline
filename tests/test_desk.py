"""Every interactive-desk command renders without crashing (fakes, no network)."""

from redline.config import Settings
from redline.interfaces import cli, desk
from research_fakes import memo_answer
from test_research import make_pipeline


def test_all_desk_commands(temp_dir, capsys):
    pipeline, _, settings = make_pipeline(temp_dir, [memo_answer()])
    settings = settings.__class__(**{**{f: getattr(settings, f) for f in settings.__slots__},
                                     "export_dir": temp_dir / "exports"})
    d = desk.ResearchDesk(settings, pipeline)
    desk.console.width = 140
    for command in ["help", "analyze test", "audit", "ask what is the gross margin?", "export",
                    "diff TEST", "peers TEST PEER1 PEER2", "insider TEST", "compare TEST PEER1",
                    "history", "bogus"]:
        assert d.handle(command) is True
    assert d.handle("quit") is False
    out = capsys.readouterr().out
    assert "AUDIT PASSED" in out and "Executive Summary" in out
    assert "Clustered selling" in out and "PEER1" in out and "TEST" in out
    assert list((temp_dir / "exports").glob("TEST-*.md"))


def test_check_without_keys_reports_problems(temp_dir, capsys, monkeypatch):
    settings = Settings.from_env({"REDLINE_DB_PATH": str(temp_dir / "a.sqlite3")})

    class NoYahoo:
        def history(self, *a, **k):
            raise LookupError("offline")

    monkeypatch.setattr("redline.data.market_yf.YahooFinanceClient", NoYahoo)
    assert desk.run_check(settings) is False
    out = capsys.readouterr().out
    assert "GEMINI_API_KEY" in out and "SQLite database" in out


def test_cli_routes_ticker_to_research_desk(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "_run_desk_command", lambda args: seen.append(list(args)) or 0)
    assert cli.main(["NVDA"]) == 0
    assert cli.main(["peers", "NVDA", "AMD"]) == 0
    assert seen == [["analyze", "NVDA"], ["peers", "NVDA", "AMD"]]


def test_one_shot_analyze_with_export_flag(temp_dir, monkeypatch):
    pipeline, _, settings = make_pipeline(temp_dir, [memo_answer()])
    settings = settings.__class__(**{**{f: getattr(settings, f) for f in settings.__slots__},
                                     "export_dir": temp_dir / "exports"})
    monkeypatch.setattr(cli.Settings, "from_env", classmethod(lambda cls: settings))
    monkeypatch.setattr(desk.ResearchPipeline, "from_settings", classmethod(lambda cls, s: pipeline))
    assert cli.main(["analyze", "TEST", "--export"]) == 0
    assert list((temp_dir / "exports").glob("TEST-*.audit.json"))
