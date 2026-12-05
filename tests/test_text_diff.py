import pytest

from redline.data.text_diff import diff_filings, diff_section
from redline.schemas.filing import FilingRecord, FilingSection


def _section(section_id: str, text: str) -> FilingSection:
    titles = {
        "1A": "Risk Factors",
        "7": "Management's Discussion and Analysis",
        "1C": "Cybersecurity",
        "7A": "Market Risk",
    }
    return FilingSection(
        section_id=section_id,
        title=titles[section_id],
        text=text,
    )


def _filing(
    filing_date: str,
    accession_number: str,
    sections: list[FilingSection],
) -> FilingRecord:
    return FilingRecord(
        cik="0000000001",
        company_name="Example Corp",
        filing_date=filing_date,
        accession_number=accession_number,
        filing_url=f"https://www.sec.gov/Archives/{accession_number}.htm",
        sections=sections,
    )


def test_diff_classifies_added_removed_and_rewritten_risks() -> None:
    prior = _section(
        "1A",
        "\n".join(
            [
                "Risks Related to Manufacturing",
                "We may experience delays in supply.",
                "A separate vendor outage could stop deliveries.",
            ]
        ),
    )
    current = _section(
        "1A",
        "\n".join(
            [
                "Risks Related to Manufacturing",
                "We have experienced significant delays in supply.",
                "Our facilities could be damaged by extreme weather.",
            ]
        ),
    )

    result = diff_section(prior, current)

    by_type = {change.change_type: change for change in result.changes}
    assert set(by_type) == {"modified", "removed", "added"}
    assert by_type["modified"].deleted_spans == ["may experience"]
    assert by_type["modified"].inserted_spans == [
        "have experienced significant"
    ]
    assert by_type["modified"].escalation_signals
    assert by_type["removed"].prior_text == "A separate vendor outage could stop deliveries."
    assert by_type["added"].current_text == (
        "Our facilities could be damaged by extreme weather."
    )


def test_diff_ignores_numeric_refresh_and_marks_reordered_units() -> None:
    prior = _section(
        "7",
        "\n".join(
            [
                "Results of Operations",
                "Revenue was $100 in FY2025.",
                "2025  2024  100  90",
                "Costs remained stable in FY2025.",
            ]
        ),
    )
    current = _section(
        "7",
        "\n".join(
            [
                "Results of Operations",
                "Costs remained stable in FY2026.",
                "2026  2025  120  100",
                "Revenue was $120 in FY2026.",
            ]
        ),
    )

    result = diff_section(prior, current)

    assert {change.change_type for change in result.changes} == {"moved"}
    assert len(result.changes) == 2
    assert result.unchanged_count == 0


def test_diff_filings_defaults_to_item_1a_and_7_and_supports_optional_items() -> None:
    prior = _filing(
        "2025-02-01",
        "prior",
        [
            _section("1A", "A risk remains."),
            _section("7", "Results of Operations\nRevenue grew."),
            _section("1C", "Cybersecurity controls are reviewed."),
        ],
    )
    current = _filing(
        "2026-02-01",
        "current",
        [
            _section("1A", "A risk remains."),
            _section("7", "Results of Operations\nRevenue grew."),
            _section("1C", "Cybersecurity controls are reviewed."),
            _section("7A", "Interest rates may change."),
        ],
    )

    default_result = diff_filings(prior, current)
    optional_result = diff_filings(
        prior,
        current,
        section_ids=("1A", "7", "1C", "7A"),
    )

    assert [section.section_id for section in default_result.sections] == ["1A", "7"]
    assert [section.section_id for section in optional_result.sections] == [
        "1A",
        "7",
        "1C",
        "7A",
    ]
    assert optional_result.sections[-1].warning == (
        "Section 7A is missing from the prior filing."
    )


def test_diff_filings_rejects_reversed_periods() -> None:
    newer = _filing("2026-02-01", "newer", [])
    older = _filing("2025-02-01", "older", [])

    with pytest.raises(ValueError, match="prior filing date"):
        diff_filings(newer, older)
