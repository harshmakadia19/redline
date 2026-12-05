"""Multi-year financial statements from SEC XBRL "company facts" (no LLM).

edgartools gives every XBRL fact a company has ever filed. This module keeps the
annual (10-K, fiscal-year) values and lays them out as one row per fiscal year,
so calculators.py can work with simple columns like `revenue` or `net_income`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable, Iterable

import pandas as pd

from .filing_cache import normalize_ticker, resolve_project_local_path

# Each line item lists the us-gaap concepts companies use for it, in order of
# preference. Companies switch tags over time (e.g. SalesRevenueNet ->
# RevenueFromContractWithCustomer...), so for each year we take the first one found.
DURATION_CONCEPTS: dict[str, list[str]] = {
    "revenue": [
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "SalesRevenueNet",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
    ],
    "cost_of_revenue": ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "pretax_income": [
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
    ],
    "income_tax": ["IncomeTaxExpenseBenefit"],
    "interest_expense": ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt"],
    "depreciation_amortization": [
        "DepreciationDepletionAndAmortization",
        "DepreciationAndAmortization",
        "DepreciationAmortizationAndAccretionNet",
    ],
    "stock_based_comp": ["ShareBasedCompensation", "AllocatedShareBasedCompensationExpense"],
    "operating_cash_flow": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "dividends_paid": ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"],
    "buybacks": ["PaymentsForRepurchaseOfCommonStock"],
    "diluted_shares": ["WeightedAverageNumberOfDilutedSharesOutstanding"],
}

INSTANT_CONCEPTS: dict[str, list[str]] = {
    "total_assets": ["Assets"],
    "total_liabilities": ["Liabilities"],
    "equity": [
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ],
    "current_assets": ["AssetsCurrent"],
    "current_liabilities": ["LiabilitiesCurrent"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsAndShortTermInvestments"],
    "inventory": ["InventoryNet"],
    "receivables": ["AccountsReceivableNetCurrent"],
    "long_term_debt": ["LongTermDebtNoncurrent", "LongTermDebt"],
    "short_term_debt": ["LongTermDebtCurrent", "DebtCurrent", "ShortTermBorrowings"],
}

LINE_ITEMS = list(DURATION_CONCEPTS) + list(INSTANT_CONCEPTS)


# ---------------------------------------------------------------------------
# Pure helpers (no network): these turn a list of XBRL facts into a tidy table.
# They are tested in tests/test_sec_edgar.py with fake facts.
# ---------------------------------------------------------------------------

def _is_annual(fact) -> bool:
    if getattr(fact, "fiscal_period", "") != "FY":
        return False
    start, end = getattr(fact, "period_start", None), getattr(fact, "period_end", None)
    if start is None or end is None:
        return False
    return 330 <= (end - start).days <= 400


def annual_values(facts: Iterable, instant: bool) -> dict[date, float]:
    """Map period_end -> value, keeping the most recently filed value for each date.

    A 10-K repeats prior years as comparatives, and later filings may restate
    them, so the latest filing wins.
    """
    best: dict[date, tuple[date, float]] = {}
    for fact in facts:
        value = getattr(fact, "numeric_value", None)
        end = getattr(fact, "period_end", None)
        if value is None or end is None:
            continue
        if not str(getattr(fact, "form_type", "")).startswith("10-K"):
            continue
        if instant:
            if getattr(fact, "period_start", None) not in (None, end):
                continue
        elif not _is_annual(fact):
            continue
        filed = getattr(fact, "filing_date", None) or date.min
        if end not in best or filed >= best[end][0]:
            best[end] = (filed, float(value))
    return {end: v for end, (_, v) in best.items()}


def _nearest(values: dict[date, float], target: date, tolerance_days: int = 10) -> float | None:
    """Instant facts sometimes land a few days off the duration end (52/53-week years)."""
    for end, value in values.items():
        if abs((end - target).days) <= tolerance_days:
            return value
    return None


def build_annual_table(facts_for, years: int) -> pd.DataFrame:
    """Build the year-by-line-item table.

    `facts_for(concept_name)` must return the list of facts for one concept.
    """
    duration_values = {
        item: [annual_values(facts_for(c), instant=False) for c in concepts]
        for item, concepts in DURATION_CONCEPTS.items()
    }
    # Fiscal year ends come from net income (every filer reports it), else revenue.
    year_ends: set[date] = set()
    for item in ("net_income", "revenue"):
        for values in duration_values[item]:
            year_ends.update(values)
        if year_ends:
            break
    year_ends_sorted = sorted(year_ends)[-years:]

    instant_values = {
        item: [annual_values(facts_for(c), instant=True) for c in concepts]
        for item, concepts in INSTANT_CONCEPTS.items()
    }

    rows = []
    for end in year_ends_sorted:
        row: dict[str, float | None] = {}
        for item, per_concept in duration_values.items():
            row[item] = next((v[end] for v in per_concept if end in v), None)
        for item, per_concept in instant_values.items():
            row[item] = next((x for x in (_nearest(v, end) for v in per_concept) if x is not None), None)
        rows.append(row)

    table = pd.DataFrame(rows, index=pd.Index(year_ends_sorted, name="fiscal_year_end"), columns=LINE_ITEMS)
    # Fill gross profit from revenue minus cost of revenue when a company doesn't tag it.
    missing_gp = table["gross_profit"].isna() & table["revenue"].notna() & table["cost_of_revenue"].notna()
    table.loc[missing_gp, "gross_profit"] = table["revenue"] - table["cost_of_revenue"]
    return table.astype(float)



@dataclass
class CompanyFinancials:
    ticker: str
    cik: str
    company_name: str
    table: pd.DataFrame  # index = fiscal year-end date (oldest first), columns = LINE_ITEMS
    sources: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, dict[str, float | None]]:
        """JSON-friendly copy of the table for the audit trail."""
        out: dict[str, dict[str, float | None]] = {}
        for idx, row in self.table.iterrows():
            out[str(idx)] = {k: (None if pd.isna(v) else float(v)) for k, v in row.items()}
        return out


class XbrlFinancialsProvider:
    """Downloads XBRL company facts through edgartools."""

    def __init__(
        self,
        identity_email: str,
        data_dir: Path,
        *,
        years: int = 5,
        company_factory: Callable[[str], object] | None = None,
    ) -> None:
        if not identity_email or "@" not in identity_email:
            raise ValueError("SEC_IDENTITY_EMAIL must be a valid contact email")
        self._identity_email = identity_email.strip()
        self._data_dir = resolve_project_local_path(data_dir)
        self._years = years
        self._company_factory = company_factory

    def _company(self, ticker: str):
        if self._company_factory is not None:
            return self._company_factory(ticker)
        import os

        from edgar import Company, set_identity

        os.environ.setdefault("EDGAR_LOCAL_DATA_DIR", str(self._data_dir / "edgar-data"))
        set_identity(f"Redline {self._identity_email}")
        return Company(ticker)

    def load(self, ticker: str) -> CompanyFinancials:
        ticker = normalize_ticker(ticker)
        company = self._company(ticker)
        if company is None or getattr(company, "not_found", False):
            raise LookupError(f"Could not find {ticker} on SEC EDGAR")
        facts = company.get_facts()
        if facts is None:
            raise LookupError(f"{ticker} has no XBRL financial data on SEC EDGAR")

        def facts_for(concept: str):
            return facts.query().by_concept(concept, exact=True).execute()

        table = build_annual_table(facts_for, self._years)
        if table.empty:
            raise LookupError(f"No annual 10-K financial data found for {ticker}")
        cik = f"{int(company.cik):010d}"
        return CompanyFinancials(
            ticker=ticker,
            cik=cik,
            company_name=str(company.name),
            table=table,
            sources=[f"SEC EDGAR XBRL company facts (10-K annual values), CIK {cik}"],
        )
