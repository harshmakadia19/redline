from __future__ import annotations

import sys
from datetime import datetime
from types import ModuleType

import pytest

from redline.data.market_yf import YahooFinanceClient


class FakeFrame:
    def __init__(self, rows: list[tuple[datetime, dict[str, float]]]) -> None:
        self.empty = not rows
        self._rows = rows

    def iterrows(self):
        return self._rows


class FakeTicker:
    def __init__(self, symbol: str, frame: FakeFrame) -> None:
        assert symbol == "AAPL"
        self.frame = frame

    def history(self, **kwargs):
        assert kwargs["auto_adjust"] is False
        return self.frame


def test_yahoo_client_maps_history_to_typed_bars(monkeypatch) -> None:
    frame = FakeFrame(
        [
            (
                datetime(2026, 1, 2),
                {"Open": 1.0, "High": 3.0, "Low": 0.5, "Close": 2.0, "Volume": 100.0},
            )
        ]
    )
    module = ModuleType("yfinance")
    module.__dict__["Ticker"] = lambda symbol: FakeTicker(symbol, frame)
    monkeypatch.setitem(sys.modules, "yfinance", module)

    bars = YahooFinanceClient().history(" aapl ")

    assert len(bars) == 1
    assert bars[0].timestamp == datetime(2026, 1, 2)
    assert bars[0].close == 2.0
    assert bars[0].volume == 100


def test_yahoo_client_rejects_blank_symbol() -> None:
    with pytest.raises(ValueError, match="ticker symbol"):
        YahooFinanceClient().history(" ")


def test_yahoo_client_reports_empty_history(monkeypatch) -> None:
    frame = FakeFrame([])
    module = ModuleType("yfinance")
    module.__dict__["Ticker"] = lambda symbol: FakeTicker(symbol, frame)
    monkeypatch.setitem(sys.modules, "yfinance", module)

    with pytest.raises(LookupError, match="No market history"):
        YahooFinanceClient().history("AAPL")
