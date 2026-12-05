"""Tests for turning raw XBRL company facts into the annual table (no network)."""

from dataclasses import dataclass
from datetime import date

from redline.data.financials import build_annual_table


@dataclass
class Fact:
    numeric_value: float
    period_end: date
    period_start: date | None
    filing_date: date
    form_type: str = "10-K"
    fiscal_period: str = "FY"


def year(y):
    return date(y - 1, 12, 31) + __import__("datetime").timedelta(days=1), date(y, 12, 31)


def duration(value, y, filed, **kw):
    start, end = year(y)
    return Fact(value, end, start, filed, **kw)


FACTS = {
    # Older years tagged SalesRevenueNet, newer ones RevenueFromContract... (a real-world switch).
    "SalesRevenueNet": [duration(80, 2021, date(2022, 2, 1))],
    "RevenueFromContractWithCustomerExcludingAssessedTax": [
        duration(90, 2022, date(2023, 2, 1)),
        duration(91, 2022, date(2024, 2, 1)),  # restated in the next 10-K: latest filing wins
        duration(100, 2023, date(2024, 2, 1)),
        Fact(25, date(2023, 3, 31), date(2023, 1, 1), date(2023, 5, 1), "10-Q", "Q1"),  # quarterly: ignored
    ],
    "NetIncomeLoss": [duration(8, 2021, date(2022, 2, 1)), duration(9, 2022, date(2023, 2, 1)),
                      duration(10, 2023, date(2024, 2, 1))],
    "Assets": [Fact(500, date(2023, 12, 30), None, date(2024, 2, 1)),  # 1 day off year end: still matched
               Fact(450, date(2022, 12, 31), None, date(2023, 2, 1))],
}


def facts_for(concept):
    return FACTS.get(concept, [])


def test_build_annual_table():
    table = build_annual_table(facts_for, years=5)
    assert [d.year for d in table.index] == [2021, 2022, 2023]
    assert list(table["revenue"]) == [80, 91, 100]
    assert list(table["net_income"]) == [8, 9, 10]
    assert table["total_assets"].iloc[-1] == 500 and table["total_assets"].iloc[1] == 450
    assert table["total_assets"].isna().iloc[0]


def test_years_limit():
    assert len(build_annual_table(facts_for, years=2)) == 2
