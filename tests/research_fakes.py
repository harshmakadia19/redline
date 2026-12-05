"""Offline fakes for the full research pipeline: no SEC, Yahoo or Gemini calls."""

from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace

import numpy as np
import pandas as pd

from redline.data.base import MarketSnapshot
from redline.data.financials import LINE_ITEMS, CompanyFinancials
from redline.data.insiders import EightKEvent, InsiderTrade, summarize_insiders
from redline.schemas import FilingRecord, FilingSection

B = 1e9  # line items in billions of USD

YEARS = [
    # Hand-picked numbers so expected ratios are easy to check by hand.
    dict(revenue=100, cost_of_revenue=60, gross_profit=40, operating_income=20, net_income=15,
         pretax_income=19, income_tax=4, interest_expense=2, depreciation_amortization=5,
         stock_based_comp=3, operating_cash_flow=22, capex=4, dividends_paid=3, buybacks=5,
         diluted_shares=10, total_assets=200, total_liabilities=100, equity=100, current_assets=80,
         current_liabilities=40, cash=30, inventory=10, receivables=15, long_term_debt=40,
         short_term_debt=10),
    dict(revenue=110, cost_of_revenue=66, gross_profit=44, operating_income=22, net_income=16.5,
         pretax_income=21, income_tax=4.2, interest_expense=2, depreciation_amortization=5.5,
         stock_based_comp=3.5, operating_cash_flow=23, capex=4.5, dividends_paid=3.5, buybacks=5.5,
         diluted_shares=10, total_assets=220, total_liabilities=110, equity=110, current_assets=90,
         current_liabilities=45, cash=35, inventory=11, receivables=16, long_term_debt=45,
         short_term_debt=10),
    dict(revenue=121, cost_of_revenue=72.6, gross_profit=48.4, operating_income=24.2,
         net_income=18.15, pretax_income=23, income_tax=4.6, interest_expense=2,
         depreciation_amortization=6, stock_based_comp=4, operating_cash_flow=25, capex=5,
         dividends_paid=4, buybacks=6, diluted_shares=10.2, total_assets=240, total_liabilities=120,
         equity=120, current_assets=100, current_liabilities=50, cash=40, inventory=12,
         receivables=20, long_term_debt=50, short_term_debt=10),
]


def sample_table(scale: float = 1.0) -> pd.DataFrame:
    rows = [{k: v * B * scale for k, v in y.items()} for y in YEARS]
    index = pd.Index([date(2023, 12, 31), date(2024, 12, 31), date(2025, 12, 31)], name="fiscal_year_end")
    return pd.DataFrame(rows, index=index, columns=LINE_ITEMS).astype(float)


def sample_prices(days: int = 252, seed: int = 7):
    rng = np.random.default_rng(seed)
    dates = [d.to_pydatetime() for d in pd.bdate_range("2025-11-01", periods=days)]
    bench_ret = rng.normal(0.0004, 0.01, days)
    stock_ret = 1.5 * bench_ret + rng.normal(0, 0.005, days)
    return dates, list(100 * np.cumprod(1 + stock_ret)), list(4000 * np.cumprod(1 + bench_ret))


RISK_PRIOR = ("Risks Related to Our Business\n"
              "We depend on a small number of suppliers for advanced chips.\n"
              "A pandemic could disrupt our operations.")
RISK_CURRENT = ("Risks Related to Our Business\n"
                "We depend on a small number of suppliers for advanced chips.\n"
                "New export controls could materially restrict our sales to China.")
BUSINESS = "Data center products generated approximately 80% of our revenue."
MDNA = "Revenue increased 10% driven by data center demand."


def filing_pair(cik: str = "0000123456"):
    def record(year: int, risk: str) -> FilingRecord:
        return FilingRecord(
            cik=cik, company_name="TEST Corp", filing_date=f"{year}-02-20",
            accession_number=f"0000123456-{str(year)[2:]}-000001",
            filing_url=f"https://www.sec.gov/Archives/test-{year}.htm",
            sections=[
                FilingSection(section_id="1", title="Business", text=BUSINESS),
                FilingSection(section_id="1A", title="Risk Factors", text=risk),
                FilingSection(section_id="7", title="MD&A", text=MDNA),
            ],
        )

    return record(2025, RISK_PRIOR), record(2026, RISK_CURRENT)


class FakeFilings:
    def latest_two_10ks(self, ticker, *, section_ids=None):
        return filing_pair()


class FakeFinancials:
    def load(self, ticker):
        scale = {"PEER1": 1.2, "PEER2": 0.8}.get(ticker, 1.0)
        return CompanyFinancials(ticker=ticker, cik="0000123456", company_name=f"{ticker} Corp",
                                 table=sample_table(scale), sources=["fake XBRL"])


class FakeMarket:
    def snapshot(self, ticker):
        dates, closes, bench = sample_prices()
        return MarketSnapshot(ticker=ticker, price=50.0, shares_outstanding=10.2 * B, forward_pe=20.0,
                              closes=closes, dates=dates, benchmark_closes=bench, benchmark_dates=dates)

    def peers(self, ticker):
        return ["PEER1", "PEER2"]


class FakeInsiders:
    def insider_summary(self, ticker, days=180):
        trades = [
            InsiderTrade(date="2026-10-01", insider="A. Exec", code="S", shares=1000, price=50),
            InsiderTrade(date="2026-10-02", insider="B. Exec", code="S", shares=2000, price=51),
            InsiderTrade(date="2026-10-03", insider="C. Director", code="S", shares=500, price=52),
            InsiderTrade(date="2026-10-04", insider="D. Director", code="P", shares=100, price=49),
            InsiderTrade(date="2026-10-05", insider="A. Exec", code="M", shares=9999, price=10),
        ]
        return summarize_insiders(trades, filings_reviewed=5, window_days=days)

    def eight_k_events(self, ticker, count=10):
        return [EightKEvent(filing_date="2026-11-01", items="2.02,9.01", accession_number="0000123456-26-000099")]


def memo_answer(gross_margin: str = "40.0%") -> dict:
    return {
        "executive_summary": "TEST Corp grew revenue at a 10.0% CAGR.",
        "overview": "Data center is about 80% of revenue [Item 1].",
        "revenue_drivers": "Revenue reached $121.00B.",
        "financial_health": f"Gross margin was {gross_margin}; FCF conversion 1.10x.",
        "capital_allocation": "ROIC was 13.8%. Three insiders sold shares.",
        "peer_valuation": "Trailing P/E is 28.10x.",
        "bull_case": "Steady growth.",
        "bear_case": "New export controls [Item 1A].",
        "claims_vs_reality": "MD&A growth matches the 10.0% CAGR.",
        "findings": [],
    }


class FakeGeminiModels:
    """Answers by schema name, like Gemini structured output would."""

    def __init__(self, memos: list[dict], audit_pass: bool = True):
        self.memos = list(memos)
        self.audit_pass = audit_pass
        self.calls: list[dict] = []

    def generate_content(self, *, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        schema = config.get("response_json_schema")
        name = schema.get("title") if schema else None
        if name is None:
            return SimpleNamespace(parsed=None, text="- 2026-11-01: earnings call held.")
        if name == "_QuantSummary":
            data = {"summary": "Margins steady; receivables outpaced revenue."}
        elif name == "_FindingsResponse":
            data = {"findings": [{
                "category": "risk", "title": "Export controls", "severity": "medium",
                "description": "New export restrictions on China sales.",
                "evidence": "New export controls could materially restrict our sales to China.",
                "source_section": "1A", "recommendation": "Monitor disclosure."}]}
        elif name == "_Explanations":
            data = {"explanations": []}
            ids = [line for line in contents.split('"change_id": "')[1:]]
            for chunk in ids:
                cid = chunk.split('"')[0]
                kind = chunk.split('"change_type": "')[1].split('"')[0]
                direction = {"added": "new", "removed": "removed"}.get(kind, "reworded")
                cur = "New export controls could materially restrict our sales to China." if kind == "added" else ""
                pri = "A pandemic could disrupt our operations." if kind == "removed" else ""
                if kind in ("modified", "moved"):
                    continue
                data["explanations"].append({
                    "change_id": cid, "direction": direction, "category": "regulatory",
                    "headline": "Risk change", "what_changed": "Disclosure changed.",
                    "why_it_matters": "Affects sales exposure.",
                    "current_quote": cur, "prior_quote": pri})
        elif name == "_ResearchDraft":
            data = self.memos.pop(0) if len(self.memos) > 1 else self.memos[0]
        elif name == "AuditResult":
            data = {"passed": self.audit_pass, "summary": "LLM review done.", "issues": []}
        elif name == "_Answer":
            data = {"answer": "Gross margin was 40.0%.", "sources": ["quant.display.gross_margin"]}
        else:
            raise AssertionError(f"unexpected schema {name}")
        return SimpleNamespace(parsed=data, text=None, usage_metadata=None)


class FakeGeminiClient:
    def __init__(self, models: FakeGeminiModels):
        self.models = models
