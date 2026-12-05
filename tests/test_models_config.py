"""Per-agent free-tier models, .env database settings, and rate-limit handling."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from redline.agents import AnalystAgent, AuditorAgent, FilingAgent, NewsAgent, QuantAgent
from redline.agents.base import AgentResponseError
from redline.config import DEFAULT_AGENT_MODELS, Settings


def test_per_agent_defaults():
    s = Settings.from_env({"GEMINI_API_KEY": "k"})
    assert AuditorAgent(s)._model == "gemini-4-hydrogen"
    assert AnalystAgent(s)._model == "gemini-3.8-flash"
    assert FilingAgent(s)._model == "gemini-3.8-flash"
    assert QuantAgent(s)._model == "gemini-3.5-flash-lite"
    assert NewsAgent(s)._model == "gemini-3.5-flash-lite"
    assert set(DEFAULT_AGENT_MODELS) == {"auditor", "analyst", "filing", "quant", "news"}


def test_precedence_agent_env_then_global():
    s = Settings.from_env({"GEMINI_API_KEY": "k", "GEMINI_MODEL": "one-model",
                           "GEMINI_MODEL_AUDITOR": "audit-model"})
    assert AuditorAgent(s)._model == "audit-model"
    assert QuantAgent(s)._model == "one-model"


def test_database_and_pipeline_settings_from_env():
    s = Settings.from_env({"REDLINE_DB_PATH": "db/runs.sqlite3", "REDLINE_EXPORT_DIR": "out",
                           "REDLINE_MAX_AUDIT_ATTEMPTS": "2", "REDLINE_USE_SEARCH": "false",
                           "REDLINE_HISTORY_YEARS": "4"})
    assert s.db_path == Path("db/runs.sqlite3") and s.export_dir == Path("out")
    assert s.max_audit_attempts == 2 and s.use_search_grounding is False and s.history_years == 4
    with pytest.raises(ValueError, match="REDLINE_MAX_AUDIT_ATTEMPTS"):
        Settings.from_env({"REDLINE_MAX_AUDIT_ATTEMPTS": "three"})


def test_sec_contact_built_from_email():
    s = Settings.from_env({"SEC_IDENTITY_EMAIL": "me@uncc.edu"})
    assert s.sec_contact == "Redline Class Project (contact: me@uncc.edu)"


class RateLimited(Exception):
    code = 429


class Flaky:
    """Fails with 429 on the main model, works on the fallback."""

    def __init__(self, fail_models):
        self.fail_models = set(fail_models)
        self.models_called = []
        self.models = self

    def generate_content(self, *, model, contents, config):
        self.models_called.append(model)
        if model in self.fail_models:
            raise RateLimited("429 RESOURCE_EXHAUSTED")
        return SimpleNamespace(parsed=None, text="OK", usage_metadata=None)


def test_rate_limit_retries_then_falls_back():
    s = Settings.from_env({"GEMINI_API_KEY": "k"})
    client = Flaky({"gemini-4-hydrogen"})
    agent = AuditorAgent(s, client=client)
    agent._retry_seconds = 0
    assert agent._generate_text("hi") == "OK"
    assert client.models_called == ["gemini-4-hydrogen"] * 4 + ["gemini-3.5-flash-lite"]
    assert agent.calls[0]["model"] == "gemini-4-hydrogen"


def test_rate_limit_everywhere_gives_clear_error():
    s = Settings.from_env({"GEMINI_API_KEY": "k"})
    agent = AuditorAgent(s, client=Flaky({"gemini-4-hydrogen", "gemini-3.5-flash-lite"}))
    agent._retry_seconds = 0
    with pytest.raises(AgentResponseError, match="rate limit"):
        agent._generate_text("hi")


class NotFound(Exception):
    code = 404


def test_unavailable_model_falls_back_immediately():
    s = Settings.from_env({"GEMINI_API_KEY": "k"})

    class Missing(Flaky):
        def generate_content(self, *, model, contents, config):
            self.models_called.append(model)
            if model == "gemini-4-hydrogen":
                raise NotFound("404 NOT_FOUND")
            return SimpleNamespace(parsed=None, text="OK", usage_metadata=None)

    client = Missing(set())
    assert AuditorAgent(s, client=client)._generate_text("hi") == "OK"
    assert client.models_called == ["gemini-4-hydrogen", "gemini-3.5-flash-lite"]


def test_structured_calls_send_plain_json_schema():
    """Regression: a Pydantic class as response_schema made Gemini reject every call (400)."""
    calls = []

    class Capture:
        models = None

        def generate_content(self, *, model, contents, config):
            calls.append(config)
            return SimpleNamespace(parsed={"summary": "ok"}, text=None, usage_metadata=None)

    client = Capture()
    client.models = client
    from redline.agents.quant_agent import _QuantSummary

    QuantAgent(Settings.from_env({"GEMINI_API_KEY": "k"}), client=client)._generate("x", _QuantSummary)
    assert "response_schema" not in calls[0]
    assert calls[0]["response_json_schema"]["title"] == "_QuantSummary"
