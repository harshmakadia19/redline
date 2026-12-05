from pathlib import Path

from redline.config import Settings


def test_from_env_strips_values_and_uses_path_overrides() -> None:
    settings = Settings.from_env(
        {
            "GEMINI_API_KEY": " key ",
            "GEMINI_MODEL": " model ",
            "SEC_IDENTITY_EMAIL": " analyst@example.com ",
            "SEC_USER_AGENT": " App (contact: test@example.com) ",
            "REDLINE_DATA_DIR": " /data/redline ",
            "REDLINE_DB_PATH": " /data/redline/audit.sqlite3 ",
        }
    )

    assert settings.gemini_api_key == "key"
    assert settings.gemini_model == "model"
    assert settings.sec_identity_email == "analyst@example.com"
    assert settings.sec_user_agent == "App (contact: test@example.com)"
    assert settings.data_dir == Path("/data/redline")
    assert settings.db_path == Path("/data/redline/audit.sqlite3")


def test_blank_optional_values_are_unset_and_paths_have_defaults() -> None:
    settings = Settings.from_env(
        {
            "GEMINI_API_KEY": " ",
            "GEMINI_MODEL": "",
            "SEC_IDENTITY_EMAIL": " ",
            "SEC_USER_AGENT": " ",
            "REDLINE_DATA_DIR": "",
            "REDLINE_DB_PATH": " ",
        }
    )

    assert settings.gemini_api_key is None
    assert settings.gemini_model is None
    assert settings.sec_identity_email is None
    assert settings.sec_user_agent is None
    assert settings.data_dir == Path(".redline/data")
    assert settings.db_path == Path(".redline/audit.sqlite3")


def test_from_env_loads_dotenv_before_reading_environment(monkeypatch) -> None:
    calls: list[bool] = []
    monkeypatch.setattr(
        "redline.config.load_dotenv",
        lambda: calls.append(True),
    )
    monkeypatch.setenv("GEMINI_MODEL", "environment-model")
    settings = Settings.from_env()

    assert calls == [True]
    assert settings.gemini_model == "environment-model"
