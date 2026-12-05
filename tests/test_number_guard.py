"""The deterministic guard catches planted numbers and advice even if Gemini says PASS."""

import pytest

from redline.core.number_guard import NumberGuard, extract_figures
from redline.core.research import ResearchPipeline
from redline.schemas import AnalysisMemo
from test_research import make_pipeline
from research_fakes import filing_pair


@pytest.fixture
def guard(temp_dir):
    pipeline, _, _ = make_pipeline(temp_dir, [{}])
    snapshot = pipeline.build_snapshot("TEST")
    return NumberGuard(snapshot, list(filing_pair()), extra_text="Insider sells $178,000")


def memo(text: str) -> AnalysisMemo:
    return AnalysisMemo(company_name="TEST Corp", filing_accession_number="x",
                        executive_summary="Summary.", financial_health=text, overview="Overview.")


@pytest.mark.parametrize("text", [
    "Gross margin was 40.0% and ROIC 13.8%.",
    "Revenue was $121 billion, up from $110 billion.",  # raw XBRL dollars
    "About 80% of revenue is data center.",  # number quoted in the filing
    "Trailing P/E is 28.10x; FCF margin fell 29 bps.",
    "Insiders sold $178,000 of stock.",
    "In 2025, Item 1A listed 3 new risks.",  # bare numbers are not checked
])
def test_verified_numbers_pass(guard, text):
    assert guard(memo(text)) == []


@pytest.mark.parametrize("text, bad", [
    ("Gross margin was a stellar 61.3%.", "61.3%"),
    ("Revenue reached $900 billion.", "$900 billion"),
    ("Trades near 30x earnings.", "30x"),  # rounding the verified 28.10x is not allowed
])
def test_planted_numbers_fail(guard, text, bad):
    issues = guard(memo(text))
    assert issues and bad in issues[0].issue and issues[0].severity == "high"


def test_advice_fails(guard):
    issues = guard(memo("We recommend buying ahead of earnings with a price target of $80."))
    assert any(i.finding_title == "Non-advisory" for i in issues)


def test_insider_selling_is_not_advice(guard):
    assert guard(memo("Three insiders were selling shares.")) == []


def test_extract_figures_kinds():
    kinds = [(f.kind, f.value) for f in extract_figures("margin 12.5% and 3.2x, $4.5B")]
    assert kinds == [("pct", 12.5), ("multiple", 3.2), ("usd", 4.5e9)]
