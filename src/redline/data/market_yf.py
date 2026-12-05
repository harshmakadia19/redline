from __future__ import annotations

import math
from datetime import datetime

from .base import MarketBar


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
