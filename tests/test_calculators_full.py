"""Unit tests proving the multi-year calculators are right.

Expected values were worked out by hand from the numbers in tests/research_fakes.py
(latest year: revenue 121, gross profit 48.4, operating income 24.2, ...).
"""

import numpy as np
import pandas as pd
import pytest

from redline.data import calculators as calc
from research_fakes import B, FakeMarket, sample_table

approx = pytest.approx


@pytest.fixture
def fin():
    return sample_table()


@pytest.fixture
def market():
    return FakeMarket().snapshot("TEST")


def test_building_blocks():
    assert calc.cagr(100, 121, 2) == approx(0.10)
    assert calc.cagr(0, 121, 2) is None  # undefined from a zero base
    assert calc.cagr(-5, 10, 2) is None
    assert calc.safe_div(1, 0) is None
    assert calc.safe_div(None, 5) is None
    assert calc.safe_div(float("nan"), 5) is None
    assert calc.bps_change(0.40, 0.42) == approx(200)
    assert calc.growth(16, 20) == approx(0.25)
    assert calc.free_cash_flow(25, -5) == 20  # capex sign does not matter


def test_profitability(fin):
    m = calc.compute_profitability_trends(fin)
    assert m["revenue_cagr"] == approx(0.10)
    assert m["revenue_growth_yoy"] == approx(0.10)
    assert m["gross_margin"] == approx(0.40)
    assert m["gross_margin_change_bps"] == approx(0, abs=1e-6)
    assert m["operating_margin"] == approx(0.20)
    assert m["net_margin"] == approx(0.15)
    assert m["free_cash_flow"] == approx(20 * B)
    assert m["fcf_margin"] == approx(20 / 121)
    assert m["fcf_margin_change_bps"] == approx((20 / 121 - 18.5 / 110) * 10_000)


def test_earnings_quality(fin):
    m = calc.compute_earnings_quality(fin)
    assert m["fcf_conversion"] == approx(20 / 18.15)
    assert m["accrual_ratio"] == approx((18.15 - 25) / 230)
    assert m["receivables_vs_revenue_growth"] == approx(0.15)
    assert m["inventory_growth"] == approx(12 / 11 - 1)
    assert m["sbc_pct_revenue"] == approx(4 / 121)


def test_leverage_and_liquidity(fin):
    m = calc.compute_leverage_and_liquidity(fin)
    assert m["total_debt"] == approx(60 * B)
    assert m["net_debt"] == approx(20 * B)
    assert m["debt_to_equity"] == approx(0.5)
    assert m["net_debt_to_ebitda"] == approx(20 / 30.2)
    assert m["interest_coverage"] == approx(12.1)
    assert m["current_ratio"] == approx(2.0)
    assert m["quick_ratio"] == approx(88 / 50)
    assert m["cash_runway_years"] is None  # positive FCF, no runway needed


def test_cash_runway_when_burning_cash(fin):
    fin = fin.copy()
    fin.loc[fin.index[-1], "operating_cash_flow"] = -5 * B  # FCF = -10B, cash = 40B
    assert calc.compute_leverage_and_liquidity(fin)["cash_runway_years"] == approx(4.0)


def test_capital_allocation(fin, market):
    m = calc.compute_capital_allocation(fin, market)
    assert m["roic"] == approx(24.2 * (1 - 0.2) / 140)  # NOPAT / (equity + debt - cash)
    assert m["roe"] == approx(18.15 / 115)
    assert m["capex_intensity"] == approx(5 / 121)
    assert m["share_count_change"] == approx(0.02)
    assert m["buyback_yield"] == approx(6 / 510)
    assert m["dividend_payout_ratio"] == approx(4 / 18.15)


def test_valuation(fin, market):
    m = calc.compute_valuation(fin, market)
    assert m["market_cap"] == approx(510 * B)
    assert m["enterprise_value"] == approx(530 * B)
    assert m["trailing_pe"] == approx(510 / 18.15)
    assert m["ev_to_ebitda"] == approx(530 / 30.2)
    assert m["price_to_fcf"] == approx(25.5)
    eps_cagr = (18.15 / 10.2 / 1.5) ** 0.5 - 1
    assert m["eps_cagr"] == approx(eps_cagr)
    assert m["peg_ratio"] == approx((510 / 18.15) / (eps_cagr * 100))
    assert m["forward_pe"] == 20.0


def test_valuation_without_market_data(fin):
    m = calc.compute_valuation(fin, None)
    assert m["trailing_pe"] is None and m["market_cap"] is None


def test_negative_earnings_give_no_pe(fin, market):
    fin = fin.copy()
    fin.loc[fin.index[-1], "net_income"] = -1 * B
    assert calc.compute_valuation(fin, market)["trailing_pe"] is None


def test_risk_and_drawdown_known_series():
    idx = pd.bdate_range("2025-01-01", periods=60)
    bench_ret = np.tile([0.01, -0.005, 0.002], 20)[:60]
    bench = pd.Series(100 * np.cumprod(1 + bench_ret), index=idx)
    stock = pd.Series(100 * np.cumprod(1 + 2 * bench_ret), index=idx)
    m = calc.compute_risk_and_drawdown(stock, bench, risk_free_rate=0.0)
    assert m["beta"] == approx(2.0, rel=1e-3)  # first return dropped consistently on both sides
    rets = stock.pct_change().dropna()
    assert m["volatility_1y"] == approx(rets.std(ddof=1) * np.sqrt(252))
    assert m["return_1y"] == approx(stock.iloc[-1] / stock.iloc[0] - 1)

    peak_then_fall = pd.Series(list(range(100, 201, 5)) + [150, 160], index=pd.bdate_range("2025-01-01", periods=23))
    assert calc.compute_risk_and_drawdown(peak_then_fall)["max_drawdown"] == approx(-0.25)


def test_risk_needs_enough_prices():
    assert calc.compute_risk_and_drawdown(pd.Series([1.0, 2.0]))["volatility_1y"] is None


def test_percentile_and_peers():
    assert calc.percentile_rank(5, [1, 5, 10, 20]) == 50.0
    assert calc.percentile_rank(None, [1]) is None
    rows = calc.benchmark_against_peers({"gross_margin": 0.4}, {"A": {"gross_margin": 0.3}, "B": {"gross_margin": 0.5}})
    gm = next(r for r in rows if r.metric == "gross_margin")
    assert gm.peer_median == approx(0.4) and gm.percentile == 50.0 and gm.peers_used == ["A", "B"]


def test_flags(fin, market):
    flags = {f.metric for f in calc.detect_flags(calc.compute_all_metrics(fin, market))}
    assert "receivables_vs_revenue_growth" in flags  # receivables +25% vs revenue +10%
    assert "debt_to_equity" not in flags


def test_formatting():
    assert calc.format_metric("gross_margin", 0.4) == "40.0%"
    assert calc.format_metric("trailing_pe", 28.0992) == "28.10x"
    assert calc.format_metric("revenue_latest", 121e9) == "$121.00B"
    assert calc.format_metric("gross_margin_change_bps", -28.9) == "-29 bps"
    assert calc.format_metric("roic", None) == "n/a"
