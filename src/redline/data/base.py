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
