from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

DIFF_MATCH_THRESHOLD = 0.60
DIFF_HEADING_MATCH_BOOST = 0.15
DIFF_SCORE_WEIGHTS = {
    "escalation": 25,
    "topic": 20,
    "size": 10,
    "position": 10,
}
DIFF_CHANGE_TYPE_WEIGHTS = {
    "added": 35,
    "removed": 30,
    "modified": 35,
    "moved": 5,
}
DIFF_TOPIC_KEYWORDS = (
    "tariff",
    "export control",
    "sanction",
    "cybersecurity",
    "litigation",
    "going concern",
    "covenant",
    "impairment",
    "material weakness",
    "customer concentration",
    "ai regulation",
)


@dataclass(frozen=True, slots=True)
class Settings:
    gemini_api_key: str | None
    gemini_model: str | None
    sec_identity_email: str | None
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
            sec_identity_email=optional_value("SEC_IDENTITY_EMAIL"),
            sec_user_agent=optional_value("SEC_USER_AGENT"),
            data_dir=Path(
                environ.get("REDLINE_DATA_DIR", "").strip() or ".redline/data"
            ),
            db_path=Path(
                environ.get("REDLINE_DB_PATH", "").strip()
                or ".redline/audit.sqlite3"
            ),
        )
