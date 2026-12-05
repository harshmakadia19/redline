"""Form 4 insider trades and recent 8-K filings via edgartools (no LLM).

All counting is plain Python, so the insider summary is deterministic.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

from pydantic import BaseModel, Field

from .filing_cache import normalize_ticker, resolve_project_local_path

_LOGGER = logging.getLogger(__name__)


class InsiderTrade(BaseModel):
    date: str
    insider: str
    code: str  # "P" = open-market purchase, "S" = open-market sale
    shares: float | None = None
    price: float | None = None


class InsiderSummary(BaseModel):
    window_days: int
    filings_reviewed: int
    buy_transactions: int
    sell_transactions: int
    shares_bought: float
    shares_sold: float
    value_bought: float
    value_sold: float
    notable: list[str] = Field(default_factory=list)
    trades: list[InsiderTrade] = Field(default_factory=list)


class EightKEvent(BaseModel):
    filing_date: str
    items: str
    accession_number: str


def summarize_insiders(
    trades: list[InsiderTrade], filings_reviewed: int, window_days: int = 180
) -> InsiderSummary:
    """Count open-market buys (code P) and sells (code S); ignore grants and exercises."""
    buys = [t for t in trades if t.code == "P"]
    sells = [t for t in trades if t.code == "S"]

    def shares(rows: list[InsiderTrade]) -> float:
        return float(sum(t.shares or 0 for t in rows))

    def value(rows: list[InsiderTrade]) -> float:
        return float(sum((t.shares or 0) * (t.price or 0) for t in rows))

    notable = []
    sellers = {t.insider for t in sells}
    if len(sellers) >= 3:
        notable.append(
            f"Clustered selling: {len(sellers)} different insiders sold shares in the window."
        )
    if buys:
        names = ", ".join(sorted({t.insider for t in buys}))
        notable.append(f"Open-market buying by: {names}.")
    return InsiderSummary(
        window_days=window_days,
        filings_reviewed=filings_reviewed,
        buy_transactions=len(buys),
        sell_transactions=len(sells),
        shares_bought=shares(buys),
        shares_sold=shares(sells),
        value_bought=value(buys),
        value_sold=value(sells),
        notable=notable,
        trades=buys + sells,
    )


def _as_list(filings: object) -> list:
    """edgartools' latest(n) returns one Filing when n == 1, else a collection."""
    if filings is None:
        return []
    if hasattr(filings, "accession_no") and not hasattr(filings, "__len__"):
        return [filings]
    try:
        return list(filings)  # type: ignore[arg-type]
    except TypeError:
        return [filings]


def _to_float(value: object) -> float | None:
    try:
        result = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return None if result != result else result  # NaN check


class InsiderProvider:
    def __init__(
        self,
        identity_email: str,
        data_dir: Path,
        *,
        company_factory: Callable[[str], object] | None = None,
    ) -> None:
        if not identity_email or "@" not in identity_email:
            raise ValueError("SEC_IDENTITY_EMAIL must be a valid contact email")
        self._identity_email = identity_email.strip()
        self._data_dir = resolve_project_local_path(data_dir)
        self._company_factory = company_factory

    def _company(self, ticker: str):
        if self._company_factory is not None:
            return self._company_factory(ticker)
        import os

        from edgar import Company, set_identity

        os.environ.setdefault("EDGAR_LOCAL_DATA_DIR", str(self._data_dir / "edgar-data"))
        set_identity(f"Redline {self._identity_email}")
        return Company(ticker)

    def eight_k_events(self, ticker: str, count: int = 10) -> list[EightKEvent]:
        company = self._company(normalize_ticker(ticker))
        filings = company.get_filings(form="8-K").latest(count)
        return [
            EightKEvent(
                filing_date=str(f.filing_date),
                items=str(getattr(f, "items", "") or ""),
                accession_number=str(f.accession_no),
            )
            for f in _as_list(filings)
        ]

    def insider_summary(
        self, ticker: str, days: int = 180, max_filings: int = 40
    ) -> InsiderSummary:
        """Reads up to `max_filings` recent Form 4s (kept small to respect SEC fair access)."""
        company = self._company(normalize_ticker(ticker))
        since = (date.today() - timedelta(days=days)).isoformat()
        filings = company.get_filings(form="4", filing_date=f"{since}:")
        latest = filings.latest(max_filings) if filings is not None and len(filings) else None
        trades: list[InsiderTrade] = []
        reviewed = 0
        for filing in _as_list(latest):
            try:
                form4 = filing.obj()
                market = form4.market_trades
            except Exception as exc:
                _LOGGER.warning(
                    "Skipping unreadable Form 4 filing %s: %s",
                    getattr(filing, "accession_no", "unknown accession"),
                    exc,
                )
                continue
            reviewed += 1
            if market is None or market.empty:
                continue
            for _, row in market.iterrows():
                trades.append(
                    InsiderTrade(
                        date=str(row.get("Date", filing.filing_date)),
                        insider=str(form4.insider_name),
                        code=str(row.get("Code", "")),
                        shares=_to_float(row.get("Shares")),
                        price=_to_float(row.get("Price")),
                    )
                )
        return summarize_insiders(trades, reviewed, days)
