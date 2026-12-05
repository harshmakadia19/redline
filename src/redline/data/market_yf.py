from __future__ import annotations

import logging
import math
from datetime import datetime

from .base import MarketBar, MarketSnapshot

BENCHMARK = "^GSPC"  # S&P 500, used for Beta
_LOGGER = logging.getLogger(__name__)

# yfinance has no reliable peer lookup, so Phase 1 uses a small hand-made map.
# You can always pass peers yourself, e.g. `peers NVDA AMD INTC AVGO`.
PEER_MAP: dict[str, list[str]] = {
    "NVDA": ["AMD", "INTC", "AVGO", "QCOM"],
    "AMD": ["NVDA", "INTC", "QCOM", "AVGO"],
    "INTC": ["AMD", "NVDA", "TXN", "QCOM"],
    "AAPL": ["MSFT", "GOOGL", "DELL", "HPQ"],
    "MSFT": ["AAPL", "GOOGL", "ORCL", "AMZN"],
    "GOOGL": ["META", "MSFT", "AMZN", "AAPL"],
    "META": ["GOOGL", "SNAP", "PINS", "AMZN"],
    "AMZN": ["WMT", "MSFT", "GOOGL", "COST"],
    "TSLA": ["GM", "F", "RIVN", "TM"],
    "JPM": ["BAC", "WFC", "C", "GS"],
    "WMT": ["COST", "TGT", "AMZN", "KR"],
    "KO": ["PEP", "KDP", "MNST"],
    "PEP": ["KO", "KDP", "MDLZ"],
    "NFLX": ["DIS", "WBD", "ROKU"],
}


class YahooFinanceClient:
    def history(
        self, symbol: str, *, period: str = "1y", interval: str = "1d"
    ) -> list[MarketBar]:
        normalized_symbol = symbol.strip().upper()
        if not normalized_symbol:
            raise ValueError("A ticker symbol is required")

        import yfinance

        frame = yfinance.Ticker(normalized_symbol).history(
            period=period,
            interval=interval,
            auto_adjust=False,
        )
        if frame.empty:
            raise LookupError(f"No market history found for {normalized_symbol}")

        bars: list[MarketBar] = []
        for timestamp, row in frame.iterrows():
            values = {
                name: float(row[name])
                for name in ("Open", "High", "Low", "Close", "Volume")
            }
            if not all(math.isfinite(value) for value in values.values()):
                raise ValueError(
                    f"Market history contains a non-finite value for {timestamp}"
                )
            bars.append(
                MarketBar(
                    timestamp=datetime.fromisoformat(str(timestamp)),
                    open=values["Open"],
                    high=values["High"],
                    low=values["Low"],
                    close=values["Close"],
                    volume=int(values["Volume"]),
                )
            )
        return bars

    def peers(self, symbol: str) -> list[str]:
        return list(PEER_MAP.get(symbol.strip().upper(), []))

    def snapshot(self, symbol: str) -> MarketSnapshot:
        """Price, shares outstanding, and one year of closes for the stock and the S&P 500."""
        normalized_symbol = symbol.strip().upper()
        if not normalized_symbol:
            raise ValueError("A ticker symbol is required")

        import yfinance

        info: dict = {}
        try:
            info = yfinance.Ticker(normalized_symbol).info or {}
        except Exception as exc:
            _LOGGER.warning(
                "Yahoo Finance company details unavailable for %s: %s",
                normalized_symbol,
                exc,
            )

        bars = self.history(normalized_symbol)
        try:
            benchmark = self.history(BENCHMARK)
        except Exception as exc:
            _LOGGER.warning("Yahoo Finance benchmark history unavailable: %s", exc)
            benchmark = []

        price = info.get("currentPrice") or info.get("regularMarketPrice") or bars[-1].close
        return MarketSnapshot(
            ticker=normalized_symbol,
            price=float(price),
            shares_outstanding=info.get("sharesOutstanding"),
            forward_pe=info.get("forwardPE"),
            closes=[bar.close for bar in bars],
            dates=[bar.timestamp for bar in bars],
            benchmark_closes=[bar.close for bar in benchmark] or None,
            benchmark_dates=[bar.timestamp for bar in benchmark] or None,
        )
