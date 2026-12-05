from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True, slots=True)
class Settings:
    gemini_api_key: str | None
    gemini_model: str | None
    sec_user_agent: str | None
    data_dir: Path
    db_path: Path

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Settings:
        if environ is None:
            load_dotenv()
            environ = os.environ

        def optional_value(name: str) -> str | None:
            return environ.get(name, "").strip() or None

        return cls(
            gemini_api_key=optional_value("GEMINI_API_KEY"),
            gemini_model=optional_value("GEMINI_MODEL"),
            sec_user_agent=optional_value("SEC_USER_AGENT"),
            data_dir=Path(
                environ.get("REDLINE_DATA_DIR", "").strip() or ".redline/data"
            ),
            db_path=Path(
                environ.get("REDLINE_DB_PATH", "").strip()
                or ".redline/audit.sqlite3"
            ),
        )
