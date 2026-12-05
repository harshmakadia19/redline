from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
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


# Free-tier friendly defaults. Flash-Lite models are the fastest and cheapest
# Gemini models and get the most generous free-tier quota in Google AI Studio.
# Note: a Gemini app plan (Google AI Plus/Pro for students) does not raise API
# limits; the API key from AI Studio has its own free tier.
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
# Per-agent free-tier defaults (chosen in the auditor design doc). The strongest
# model reviews, a mid-size model writes, and the cheap Flash-Lite model does
# the high-volume work. Order of precedence for each agent:
#   GEMINI_MODEL_<AGENT> in .env  >  GEMINI_MODEL in .env  >  default below.
DEFAULT_AGENT_MODELS: dict[str, str] = {
    "auditor": "gemini-4-hydrogen",
    "analyst": "gemini-3.8-flash",
    "filing": "gemini-3.8-flash",
    "quant": "gemini-3.5-flash-lite",
    "news": "gemini-3.5-flash-lite",
}
# Tried automatically if a model hits its free-tier limit or is not available.
DEFAULT_FALLBACK_MODEL = "gemini-3.5-flash-lite"


def _int_value(environ: Mapping[str, str], name: str, default: int) -> int:
    raw = environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a whole number, got {raw!r}") from exc


def _bool_value(environ: Mapping[str, str], name: str, default: bool) -> bool:
    raw = environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


@dataclass(frozen=True, slots=True)
class Settings:
    """Every setting comes from environment variables (normally your .env file).

    Nothing secret is hardcoded. See .env.example for the full list.
    """

    # --- Gemini ---
    gemini_api_key: str | None
    gemini_model: str | None
    # --- SEC EDGAR ---
    sec_identity_email: str | None
    sec_user_agent: str | None
    # --- Storage / database ---
    data_dir: Path
    db_path: Path
    export_dir: Path = Path("exports")
    gemini_fallback_model: str | None = DEFAULT_FALLBACK_MODEL
    agent_models: dict[str, str] = field(default_factory=dict)  # from GEMINI_MODEL_<AGENT>
    # --- Pipeline behaviour ---
    max_audit_attempts: int = 3
    use_search_grounding: bool = True
    history_years: int = 5
    max_section_chars: int = 30_000  # per filing section, keeps prompts inside free-tier limits
    risk_free_rate: float = 0.04

    @property
    def model_name(self) -> str:
        """The general Gemini model (falls back to DEFAULT_GEMINI_MODEL)."""
        return self.gemini_model or DEFAULT_GEMINI_MODEL

    def model_for(self, agent: str | None) -> str:
        """Model for one agent: GEMINI_MODEL_<AGENT> > GEMINI_MODEL > per-agent default."""
        if agent and agent in self.agent_models:
            return self.agent_models[agent]
        if self.gemini_model:
            return self.gemini_model
        return DEFAULT_AGENT_MODELS.get(agent or "", DEFAULT_GEMINI_MODEL)

    @property
    def sec_contact(self) -> str | None:
        """User-Agent for raw SEC requests. Built from the email if SEC_USER_AGENT is blank."""
        if self.sec_user_agent:
            return self.sec_user_agent
        if self.sec_identity_email:
            return f"Redline Class Project (contact: {self.sec_identity_email})"
        return None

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
            agent_models={
                agent: value
                for agent in DEFAULT_AGENT_MODELS
                if (value := optional_value(f"GEMINI_MODEL_{agent.upper()}"))
            },
            gemini_fallback_model=(
                optional_value("GEMINI_FALLBACK_MODEL") or DEFAULT_FALLBACK_MODEL
            ),
            export_dir=Path(
                environ.get("REDLINE_EXPORT_DIR", "").strip() or "exports"
            ),
            max_audit_attempts=_int_value(environ, "REDLINE_MAX_AUDIT_ATTEMPTS", 3),
            use_search_grounding=_bool_value(environ, "REDLINE_USE_SEARCH", True),
            history_years=_int_value(environ, "REDLINE_HISTORY_YEARS", 5),
        )
