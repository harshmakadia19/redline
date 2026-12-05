"""Deterministic financial math. This is the ONLY place Redline computes numbers.

Gemini never does arithmetic. The first four functions below compute single
ratios exactly (Decimal). The rest work on the multi-year table from
financials.py (one row per fiscal year, oldest first) and return flat dicts of
floats, with None whenever an input is missing (never a guess).

Ratios are decimals: 0.25 means 25%.
"""

from __future__ import annotations

import math
from decimal import Decimal

import numpy as np
import pandas as pd

from ..schemas.quant import FinancialMetric, MetricFlag, PeerBenchmark, QuantReport
from .base import MarketSnapshot


def _ratio(
    name: str,
    numerator: int | float | Decimal,
    denominator: int | float | Decimal,
    *,
    period: str,
    formula: str,
) -> FinancialMetric:
    numerator_value = Decimal(str(numerator))
    denominator_value = Decimal(str(denominator))

    if not numerator_value.is_finite() or not denominator_value.is_finite():
        raise ValueError("Ratio inputs must be finite numbers")
    if denominator_value == 0:
        raise ZeroDivisionError(f"{name} is undefined when its denominator is zero")

    value = float(numerator_value / denominator_value)
    return FinancialMetric(
        name=name,
        value=value,
        unit="ratio",
        period=period,
        formula=formula,
    )


def calculate_revenue_growth(
    current_revenue: int | float | Decimal,
    prior_revenue: int | float | Decimal,
    *,
    period: str,
) -> FinancialMetric:
    return _ratio(
        "revenue_growth",
        Decimal(str(current_revenue)) - Decimal(str(prior_revenue)),
        prior_revenue,
        period=period,
        formula="(current_revenue - prior_revenue) / prior_revenue",
    )


def calculate_net_margin(
    net_income: int | float | Decimal,
    revenue: int | float | Decimal,
    *,
    period: str,
) -> FinancialMetric:
    return _ratio(
        "net_margin",
        net_income,
        revenue,
        period=period,
        formula="net_income / revenue",
    )


def calculate_current_ratio(
    current_assets: int | float | Decimal,
    current_liabilities: int | float | Decimal,
    *,
    period: str,
) -> FinancialMetric:
    return _ratio(
        "current_ratio",
        current_assets,
        current_liabilities,
        period=period,
        formula="current_assets / current_liabilities",
    )


def calculate_debt_to_equity(
    total_debt: int | float | Decimal,
    total_equity: int | float | Decimal,
    *,
    period: str,
) -> FinancialMetric:
    return _ratio(
        "debt_to_equity",
        total_debt,
        total_equity,
        period=period,
        formula="total_debt / total_equity",
    )


# ===========================================================================
# Multi-year calculators used by the full research pipeline
# ===========================================================================

def _series(values: list[float] | None, dates: list | None) -> pd.Series:
    if not values:
        return pd.Series(dtype=float)
    index = pd.to_datetime(dates) if dates and len(dates) == len(values) else None
    series = pd.Series(values, index=index, dtype=float)
    if index is not None:
        series.index = series.index.tz_localize(None) if series.index.tz is not None else series.index
        series.index = series.index.normalize()
    return series

TRADING_DAYS = 252


# ---------------------------------------------------------------------------
# Small building blocks
# ---------------------------------------------------------------------------

def _num(value) -> float | None:
    """Turn NaN/None into None so missing data never sneaks into a formula."""
    if value is None:
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(value) or math.isinf(value) else value


def safe_div(numerator, denominator) -> float | None:
    n, d = _num(numerator), _num(denominator)
    if n is None or d is None or d == 0:
        return None
    return n / d


def cagr(start, end, years: float) -> float | None:
    """Compound annual growth rate. Undefined when the start value is not positive."""
    s, e = _num(start), _num(end)
    if s is None or e is None or years <= 0 or s <= 0 or e < 0:
        return None
    return (e / s) ** (1 / years) - 1


def growth(previous, current) -> float | None:
    p = _num(previous)
    if p is None or p == 0:
        return None
    c = _num(current)
    return None if c is None else (c - p) / abs(p)


def bps_change(old_ratio, new_ratio) -> float | None:
    """Change between two ratios in basis points (1% = 100 bps)."""
    o, n = _num(old_ratio), _num(new_ratio)
    return None if o is None or n is None else (n - o) * 10_000


def average(a, b) -> float | None:
    a, b = _num(a), _num(b)
    if a is None:
        return b
    if b is None:
        return a
    return (a + b) / 2


def _last(fin: pd.DataFrame, column: str, offset: int = 0):
    """Value of a line item `offset` years before the latest year."""
    if column not in fin or len(fin) <= offset:
        return None
    return _num(fin[column].iloc[-1 - offset])


def free_cash_flow(ocf, capex) -> float | None:
    o, c = _num(ocf), _num(capex)
    if o is None:
        return None
    return o - abs(c or 0.0)


def total_debt(fin: pd.DataFrame, offset: int = 0) -> float | None:
    long_term, short_term = _last(fin, "long_term_debt", offset), _last(fin, "short_term_debt", offset)
    if long_term is None and short_term is None:
        return None
    return (long_term or 0.0) + (short_term or 0.0)


def ebitda(fin: pd.DataFrame, offset: int = 0) -> float | None:
    op = _last(fin, "operating_income", offset)
    if op is None:
        return None
    return op + (_last(fin, "depreciation_amortization", offset) or 0.0)


def effective_tax_rate(fin: pd.DataFrame) -> float:
    """Tax / pretax income, kept between 0% and 50%. Falls back to the 21% US statutory rate."""
    rate = safe_div(_last(fin, "income_tax"), _last(fin, "pretax_income"))
    if rate is None or rate < 0 or rate > 0.5:
        return 0.21
    return rate


# ---------------------------------------------------------------------------
# The six calculator tools the Quant Agent can call
# ---------------------------------------------------------------------------

def compute_profitability_trends(fin: pd.DataFrame) -> dict[str, float | None]:
    years = len(fin) - 1
    out: dict[str, float | None] = {
        "years_of_history": float(len(fin)),
        "revenue_latest": _last(fin, "revenue"),
        "revenue_cagr": cagr(fin["revenue"].iloc[0], fin["revenue"].iloc[-1], years) if years > 0 else None,
        "revenue_growth_yoy": growth(_last(fin, "revenue", 1), _last(fin, "revenue")),
    }
    for name, column in [
        ("gross_margin", "gross_profit"),
        ("operating_margin", "operating_income"),
        ("net_margin", "net_income"),
    ]:
        now = safe_div(_last(fin, column), _last(fin, "revenue"))
        prior = safe_div(_last(fin, column, 1), _last(fin, "revenue", 1))
        out[name] = now
        out[f"{name}_change_bps"] = bps_change(prior, now)

    fcf_now = free_cash_flow(_last(fin, "operating_cash_flow"), _last(fin, "capex"))
    fcf_prior = free_cash_flow(_last(fin, "operating_cash_flow", 1), _last(fin, "capex", 1))
    out["free_cash_flow"] = fcf_now
    out["fcf_margin"] = safe_div(fcf_now, _last(fin, "revenue"))
    out["fcf_margin_change_bps"] = bps_change(
        safe_div(fcf_prior, _last(fin, "revenue", 1)), out["fcf_margin"]
    )
    return out


def compute_earnings_quality(fin: pd.DataFrame) -> dict[str, float | None]:
    net_income = _last(fin, "net_income")
    ocf = _last(fin, "operating_cash_flow")
    fcf = free_cash_flow(ocf, _last(fin, "capex"))
    avg_assets = average(_last(fin, "total_assets"), _last(fin, "total_assets", 1))
    accruals = None if net_income is None or ocf is None else net_income - ocf
    revenue_growth = growth(_last(fin, "revenue", 1), _last(fin, "revenue"))
    receivables_growth = growth(_last(fin, "receivables", 1), _last(fin, "receivables"))
    inventory_growth = growth(_last(fin, "inventory", 1), _last(fin, "inventory"))
    return {
        # Above 1.0 means cash earnings exceed accounting earnings (a good sign).
        "fcf_conversion": safe_div(fcf, net_income) if (net_income or 0) > 0 else None,
        # Sloan accrual ratio: large positive values mean earnings lean on accruals, not cash.
        "accrual_ratio": safe_div(accruals, avg_assets),
        "receivables_growth": receivables_growth,
        "inventory_growth": inventory_growth,
        "receivables_vs_revenue_growth": (
            None if receivables_growth is None or revenue_growth is None else receivables_growth - revenue_growth
        ),
        "inventory_vs_revenue_growth": (
            None if inventory_growth is None or revenue_growth is None else inventory_growth - revenue_growth
        ),
        "sbc_pct_revenue": safe_div(_last(fin, "stock_based_comp"), _last(fin, "revenue")),
    }


def compute_leverage_and_liquidity(fin: pd.DataFrame) -> dict[str, float | None]:
    debt = total_debt(fin)
    cash = _last(fin, "cash")
    net_debt = None if debt is None else debt - (cash or 0.0)
    current_assets = _last(fin, "current_assets")
    inventory = _last(fin, "inventory") or 0.0
    fcf = free_cash_flow(_last(fin, "operating_cash_flow"), _last(fin, "capex"))
    interest = _last(fin, "interest_expense")
    return {
        "total_debt": debt,
        "net_debt": net_debt,
        "debt_to_equity": safe_div(debt, _last(fin, "equity")),
        "net_debt_to_ebitda": safe_div(net_debt, ebitda(fin)),
        "interest_coverage": safe_div(_last(fin, "operating_income"), abs(interest) if interest else None),
        "current_ratio": safe_div(current_assets, _last(fin, "current_liabilities")),
        "quick_ratio": safe_div(
            None if current_assets is None else current_assets - inventory, _last(fin, "current_liabilities")
        ),
        # Only meaningful when the company burns cash: years of cash left at the current burn rate.
        "cash_runway_years": safe_div(cash, -fcf) if fcf is not None and fcf < 0 else None,
    }


def compute_capital_allocation(fin: pd.DataFrame, market: MarketSnapshot | None = None) -> dict[str, float | None]:
    op_income = _last(fin, "operating_income")
    nopat = None if op_income is None else op_income * (1 - effective_tax_rate(fin))
    debt, equity, cash = total_debt(fin), _last(fin, "equity"), _last(fin, "cash")
    invested_capital = None if equity is None else equity + (debt or 0.0) - (cash or 0.0)
    if invested_capital is not None and invested_capital <= 0:
        invested_capital = None  # ROIC is meaningless on zero or negative invested capital.
    buybacks = _last(fin, "buybacks")
    market_cap = market.market_cap if market else None
    net_income = _last(fin, "net_income")
    return {
        "roic": safe_div(nopat, invested_capital),
        "roe": safe_div(net_income, average(equity, _last(fin, "equity", 1))),
        "capex_intensity": safe_div(abs(_last(fin, "capex") or 0.0) or None, _last(fin, "revenue")),
        "share_count_change": growth(_last(fin, "diluted_shares", 1), _last(fin, "diluted_shares")),
        "buyback_yield": safe_div(abs(buybacks) if buybacks else None, market_cap),
        "dividend_payout_ratio": (
            safe_div(abs(_last(fin, "dividends_paid") or 0.0), net_income) if (net_income or 0) > 0 else None
        ),
    }


def compute_valuation(fin: pd.DataFrame, market: MarketSnapshot | None) -> dict[str, float | None]:
    market_cap = market.market_cap if market else None
    debt = total_debt(fin)
    enterprise_value = None if market_cap is None else market_cap + (debt or 0.0) - (_last(fin, "cash") or 0.0)
    net_income = _last(fin, "net_income")
    fcf = free_cash_flow(_last(fin, "operating_cash_flow"), _last(fin, "capex"))
    trailing_pe = safe_div(market_cap, net_income) if (net_income or 0) > 0 else None

    # PEG uses the multi-year CAGR of earnings per diluted share, in percentage points.
    eps_series = fin["net_income"] / fin["diluted_shares"]
    eps_growth = cagr(eps_series.iloc[0], eps_series.iloc[-1], len(fin) - 1) if len(fin) > 1 else None
    peg = safe_div(trailing_pe, eps_growth * 100) if eps_growth and eps_growth > 0 else None

    return {
        "market_cap": market_cap,
        "enterprise_value": enterprise_value,
        "trailing_pe": trailing_pe,
        "forward_pe": _num(market.forward_pe) if market else None,
        "ev_to_ebitda": safe_div(enterprise_value, ebitda(fin)) if (ebitda(fin) or 0) > 0 else None,
        "price_to_fcf": safe_div(market_cap, fcf) if (fcf or 0) > 0 else None,
        "eps_cagr": eps_growth,
        "peg_ratio": peg,
    }


def compute_risk_and_drawdown(
    prices: pd.Series, benchmark: pd.Series | None = None, risk_free_rate: float = 0.04
) -> dict[str, float | None]:
    prices = prices.dropna() if prices is not None else pd.Series(dtype=float)
    if len(prices) < 20:
        return {"beta": None, "volatility_1y": None, "max_drawdown": None, "return_1y": None, "sharpe_ratio": None}

    returns = prices.pct_change().dropna()
    volatility = float(returns.std(ddof=1) * np.sqrt(TRADING_DAYS))
    total_return = float(prices.iloc[-1] / prices.iloc[0] - 1)
    running_peak = prices.cummax()
    max_drawdown = float((prices / running_peak - 1).min())  # e.g. -0.35 for a 35% fall

    beta = None
    if benchmark is not None and len(benchmark.dropna()) >= 20:
        joined = pd.concat([returns, benchmark.dropna().pct_change()], axis=1, join="inner").dropna()
        if len(joined) >= 20:
            cov = np.cov(joined.iloc[:, 0], joined.iloc[:, 1], ddof=1)
            beta = float(cov[0, 1] / cov[1, 1]) if cov[1, 1] else None

    return {
        "beta": beta,
        "volatility_1y": volatility,
        "max_drawdown": max_drawdown,
        "return_1y": total_return,
        "sharpe_ratio": safe_div(total_return - risk_free_rate, volatility),
    }


# ---------------------------------------------------------------------------
# Peer benchmarking
# ---------------------------------------------------------------------------

def percentile_rank(value, peer_values: list) -> float | None:
    """Share of peers the company beats or ties, 0 to 100."""
    v = _num(value)
    peers = [p for p in (_num(x) for x in peer_values) if p is not None]
    if v is None or not peers:
        return None
    return 100.0 * sum(1 for p in peers if p <= v) / len(peers)


PEER_METRICS = ["gross_margin", "operating_margin", "roic", "debt_to_equity", "trailing_pe", "ev_to_ebitda"]


def benchmark_against_peers(company: dict, peers: dict[str, dict]) -> list[PeerBenchmark]:
    """`company` and each value in `peers` are flat metric dicts from compute_all_metrics."""
    results = []
    for metric in PEER_METRICS:
        values = {t: m.get(metric) for t, m in peers.items() if m.get(metric) is not None}
        median = float(np.median(list(values.values()))) if values else None
        results.append(
            PeerBenchmark(
                metric=metric,
                company_value=company.get(metric),
                peer_median=median,
                percentile=percentile_rank(company.get(metric), list(values.values())),
                peers_used=sorted(values),
            )
        )
    return results


# ---------------------------------------------------------------------------
# Everything at once, plus rule-based anomaly flags and display formatting
# ---------------------------------------------------------------------------

def compute_all_metrics(fin: pd.DataFrame, market: MarketSnapshot | None, risk_free_rate: float = 0.04) -> dict:
    metrics: dict[str, float | None] = {}
    metrics.update(compute_profitability_trends(fin))
    metrics.update(compute_earnings_quality(fin))
    metrics.update(compute_leverage_and_liquidity(fin))
    metrics.update(compute_capital_allocation(fin, market))
    metrics.update(compute_valuation(fin, market))
    if market is not None:
        metrics.update(
            compute_risk_and_drawdown(
                _series(market.closes, market.dates),
                _series(market.benchmark_closes, market.benchmark_dates),
                risk_free_rate,
            )
        )
    return metrics


def detect_flags(m: dict) -> list[MetricFlag]:
    """Simple, explainable thresholds. Tune them as you learn more finance."""
    flags: list[MetricFlag] = []

    def flag(metric, severity, message):
        flags.append(MetricFlag(metric=metric, severity=severity, message=message))

    def get(key):
        return m.get(key)

    if get("fcf_conversion") is not None and get("fcf_conversion") < 0.8:
        flag("fcf_conversion", "medium", "Free cash flow is well below net income; earnings may be less cash-backed.")
    if get("accrual_ratio") is not None and get("accrual_ratio") > 0.10:
        flag("accrual_ratio", "high", "High accrual ratio: reported earnings rely heavily on non-cash accruals.")
    if get("receivables_vs_revenue_growth") is not None and get("receivables_vs_revenue_growth") > 0.10:
        flag("receivables_vs_revenue_growth", "medium", "Receivables grew more than 10 points faster than revenue.")
    if get("inventory_vs_revenue_growth") is not None and get("inventory_vs_revenue_growth") > 0.10:
        flag("inventory_vs_revenue_growth", "medium", "Inventory grew more than 10 points faster than revenue.")
    if get("sbc_pct_revenue") is not None and get("sbc_pct_revenue") > 0.10:
        flag("sbc_pct_revenue", "medium", "Stock-based compensation exceeds 10% of revenue.")
    for margin in ("gross_margin", "operating_margin"):
        change = get(f"{margin}_change_bps")
        if change is not None and change < -200:
            flag(f"{margin}_change_bps", "high", f"{margin.replace('_', ' ').title()} compressed by more than 200 bps YoY.")
    if get("debt_to_equity") is not None and get("debt_to_equity") > 2:
        flag("debt_to_equity", "medium", "Debt is more than twice shareholders' equity.")
    if get("net_debt_to_ebitda") is not None and get("net_debt_to_ebitda") > 3:
        flag("net_debt_to_ebitda", "high", "Net debt is more than 3x EBITDA.")
    if get("interest_coverage") is not None and get("interest_coverage") < 3:
        flag("interest_coverage", "high", "Operating income covers interest less than 3 times.")
    if get("current_ratio") is not None and get("current_ratio") < 1:
        flag("current_ratio", "medium", "Current liabilities exceed current assets.")
    if get("share_count_change") is not None and get("share_count_change") > 0.02:
        flag("share_count_change", "medium", "Diluted share count rose more than 2% YoY (dilution).")
    if get("max_drawdown") is not None and get("max_drawdown") < -0.4:
        flag("max_drawdown", "medium", "The stock fell more than 40% from a peak within the last year.")
    return flags


# How each metric should be shown in prose. Anything not listed is a plain number.
PERCENT_METRICS = {
    "revenue_cagr", "revenue_growth_yoy", "gross_margin", "operating_margin", "net_margin", "fcf_margin",
    "accrual_ratio", "receivables_growth", "inventory_growth", "receivables_vs_revenue_growth",
    "inventory_vs_revenue_growth", "sbc_pct_revenue", "roic", "roe", "capex_intensity", "share_count_change",
    "buyback_yield", "dividend_payout_ratio", "eps_cagr", "volatility_1y", "max_drawdown", "return_1y",
}
MULTIPLE_METRICS = {
    "fcf_conversion", "debt_to_equity", "net_debt_to_ebitda", "interest_coverage", "current_ratio",
    "quick_ratio", "trailing_pe", "forward_pe", "ev_to_ebitda", "price_to_fcf", "peg_ratio",
}
DOLLAR_METRICS = {"revenue_latest", "free_cash_flow", "total_debt", "net_debt", "market_cap", "enterprise_value"}
BPS_METRICS = {k for k in [
    "gross_margin_change_bps", "operating_margin_change_bps", "net_margin_change_bps", "fcf_margin_change_bps"
]}


def format_dollars(value: float) -> str:
    sign = "-" if value < 0 else ""
    value = abs(value)
    for unit, size in (("T", 1e12), ("B", 1e9), ("M", 1e6)):
        if value >= size:
            return f"{sign}${value / size:.2f}{unit}"
    return f"{sign}${value:,.0f}"


def format_metric(key: str, value: float | None) -> str:
    if value is None:
        return "n/a"
    if key in PERCENT_METRICS:
        return f"{value * 100:.1f}%"
    if key in MULTIPLE_METRICS:
        return f"{value:.2f}x"
    if key in DOLLAR_METRICS:
        return format_dollars(value)
    if key in BPS_METRICS:
        return f"{value:+.0f} bps"
    return f"{value:.2f}"


def format_all(metrics: dict) -> dict[str, str]:
    return {key: format_metric(key, value) for key, value in metrics.items()}


FORMULAS = {
    "revenue_cagr": "(revenue_latest / revenue_first) ** (1 / years) - 1",
    "revenue_growth_yoy": "(revenue - prior_revenue) / prior_revenue",
    "gross_margin": "gross_profit / revenue",
    "operating_margin": "operating_income / revenue",
    "net_margin": "net_income / revenue",
    "free_cash_flow": "operating_cash_flow - capex",
    "fcf_margin": "free_cash_flow / revenue",
    "fcf_conversion": "free_cash_flow / net_income",
    "accrual_ratio": "(net_income - operating_cash_flow) / average_total_assets",
    "sbc_pct_revenue": "stock_based_comp / revenue",
    "debt_to_equity": "(long_term_debt + short_term_debt) / equity",
    "net_debt_to_ebitda": "(total_debt - cash) / (operating_income + D&A)",
    "interest_coverage": "operating_income / interest_expense",
    "current_ratio": "current_assets / current_liabilities",
    "quick_ratio": "(current_assets - inventory) / current_liabilities",
    "roic": "operating_income * (1 - tax_rate) / (equity + debt - cash)",
    "roe": "net_income / average_equity",
    "trailing_pe": "market_cap / net_income",
    "ev_to_ebitda": "(market_cap + debt - cash) / EBITDA",
    "price_to_fcf": "market_cap / free_cash_flow",
    "peg_ratio": "trailing_pe / (eps_cagr * 100)",
    "beta": "cov(stock_returns, sp500_returns) / var(sp500_returns)",
    "volatility_1y": "std(daily_returns) * sqrt(252)",
    "max_drawdown": "min(price / running_peak - 1)",
    "sharpe_ratio": "(return_1y - risk_free_rate) / volatility_1y",
}


def _unit(key: str) -> str:
    if key in PERCENT_METRICS:
        return "ratio"
    if key in MULTIPLE_METRICS:
        return "x"
    if key in DOLLAR_METRICS:
        return "USD"
    if key in BPS_METRICS:
        return "bps"
    return "number"


def metrics_to_report(metrics: dict[str, float | None], period: str) -> QuantReport:
    """Turn the flat metric dict into the project's QuantReport schema (skips n/a values)."""
    return QuantReport(
        metrics=[
            FinancialMetric(
                name=key,
                value=float(value),
                unit=_unit(key),
                period=period,
                formula=FORMULAS.get(key),
            )
            for key, value in metrics.items()
            if value is not None and math.isfinite(value)
        ]
    )
