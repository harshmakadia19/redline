import pytest
from pydantic import ValidationError

from redline.schemas import (
    AnalysisMemo,
    FilingRecord,
    FilingSection,
    FinancialMetric,
    MemoFinding,
    QuantReport,
)


def test_filing_schema_preserves_cik_leading_zeroes(filing: FilingRecord) -> None:
    assert filing.cik == "0000123456"
    assert filing.sections[0].section_id == "1A"


@pytest.mark.parametrize(
    "cik",
    ["", "abc", "12345678901"],
)
def test_filing_schema_rejects_invalid_cik(cik: str) -> None:
    with pytest.raises(ValidationError):
        FilingRecord(
            cik=cik,
            company_name="Example Corp",
            filing_date="2026-03-01",
            accession_number="accession",
            filing_url="https://www.sec.gov/Archives/example.htm",
        )


def test_quant_schema_rejects_non_finite_metric_values() -> None:
    with pytest.raises(ValidationError):
        FinancialMetric(
            name="revenue_growth",
            value=float("nan"),
            unit="ratio",
            period="FY2026",
        )


def test_memo_schema_rejects_unknown_severity() -> None:
    with pytest.raises(ValidationError):
        MemoFinding(
            category="disclosure",
            title="Risk disclosure",
            severity="urgent",
            description="Review the wording.",
            evidence="Risk section.",
            source_section="1A",
            recommendation="Clarify the exposure.",
        )


def test_memo_schema_supports_nested_quantitative_results() -> None:
    report = QuantReport(
        metrics=[
            FinancialMetric(
                name="net_margin",
                value=0.1,
                unit="ratio",
                period="FY2026",
            )
        ]
    )
    memo = AnalysisMemo(
        company_name="Example Corp",
        filing_accession_number="0000123456-26-000001",
        executive_summary="Review completed.",
        quantitative_analysis=report,
    )

    assert memo.quantitative_analysis is not None
    assert memo.quantitative_analysis.metrics[0].value == 0.1
    assert memo.generated_at.tzinfo is not None


def test_filing_section_rejects_blank_content() -> None:
    with pytest.raises(ValidationError):
        FilingSection(section_id="1A", title="Risk Factors", text=" ")
