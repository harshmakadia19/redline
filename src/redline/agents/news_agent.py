import logging

from .base import GeminiAgent

_LOGGER = logging.getLogger(__name__)


class NewsAgent(GeminiAgent):
    """Optional: news after the latest filing date, via Google Search grounding."""

    agent_key = "news"

    def brief(self, company: str, ticker: str, since: str) -> str:
        try:
            return self._generate_text(
                f"Using Google Search, list in at most 5 dated bullets the most "
                f"important news about {company} ({ticker}) since {since}: earnings "
                f"reactions, regulatory actions, major deals, leadership changes. "
                f"Facts only, no investment advice.",
                google_search=True,
            )
        except Exception as exc:
            _LOGGER.warning("News grounding unavailable for %s: %s", ticker, exc)
            return ""  # grounding is optional; the memo still works from filings alone
