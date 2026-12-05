from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from ..schemas.filing import FilingRecord


@dataclass(frozen=True, slots=True)
class MarketBar:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int


class FilingProvider(Protocol):
    def latest_10k(self, cik: str) -> FilingRecord: ...


class MarketDataProvider(Protocol):
    def history(
        self, symbol: str, *, period: str = "1y", interval: str = "1d"
    ) -> list[MarketBar]: ...


@dataclass(slots=True)
class MarketSnapshot:
    """Price data for one ticker, from any MarketDataProvider implementation."""

    ticker: str
    price: float | None = None
    shares_outstanding: float | None = None
    forward_pe: float | None = None  # vendor consensus figure, not computed by Redline
    closes: list[float] | None = None  # ~1 year of daily closes, oldest first
    dates: list[datetime] | None = None
    benchmark_closes: list[float] | None = None  # S&P 500 over the same days
    benchmark_dates: list[datetime] | None = None

    @property
    def market_cap(self) -> float | None:
        if self.price is None or self.shares_outstanding is None:
            return None
        return self.price * self.shares_outstanding
