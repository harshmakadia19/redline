from datetime import date

from redline.core.diff_verifier import verify_diff_explanations
from redline.schemas.filing import (
    ChangeCandidate,
    ChangeExplanation,
    RiskDiff,
    SectionDiff,
)


def _candidate(
    *,
    change_type: str = "added",
    prior_text: str = "",
    current_text: str = "Tariff rates could increase by 10%.",
    escalation_signals: list[str] | None = None,
) -> ChangeCandidate:
    return ChangeCandidate(
        change_id="D-1A-001",
        section_id="1A",
        change_type=change_type,
        prior_text=prior_text,
        current_text=current_text,
        inserted_spans=[current_text] if not prior_text else [],
        deleted_spans=[prior_text] if prior_text and current_text else [],
        similarity_score=0.7,
        change_ratio=0.2,
        materiality_score=75,
        escalation_signals=escalation_signals or [],
    )


def _risk_diff(candidate: ChangeCandidate) -> RiskDiff:
    return RiskDiff(
        cik="0000123456",
        company_name="Example Corp",
        prior_filing_date=date(2025, 2, 1),
        current_filing_date=date(2026, 2, 1),
        prior_accession_number="0000123456-25-000001",
        current_accession_number="0000123456-26-000001",
        prior_filing_url="https://www.sec.gov/prior.htm",
        current_filing_url="https://www.sec.gov/current.htm",
        sections=[
            SectionDiff(
                section_id="1A",
                title="Risk Factors",
                changes=[candidate],
                unchanged_count=0,
            )
        ],
    )


def _explanation(**updates: str) -> ChangeExplanation:
    values = {
        "change_id": "D-1A-001",
        "direction": "new",
        "category": "regulatory",
        "headline": "New tariff exposure",
        "what_changed": "The filing newly describes a potential 10% tariff increase.",
        "why_it_matters": "The exposure could affect reported costs by 10%.",
        "current_quote": "Tariff rates could\n increase by 10%.",
        "prior_quote": "",
    }
    values.update(updates)
    return ChangeExplanation(**values)


def test_verifier_accepts_grounded_quotes_and_supported_numbers() -> None:
    candidate = _candidate()
    explanation = _explanation()

    report = verify_diff_explanations(_risk_diff(candidate), [explanation])

    assert report.passed is True
    assert report.issues == []


def test_verifier_accepts_removed_change_quoted_from_prior_filing() -> None:
    prior_text = "The company faces a risk of delays."
    candidate = _candidate(
        change_type="removed",
        prior_text=prior_text,
        current_text="",
    )
    explanation = _explanation(
        direction="removed",
        headline="Delay risk removed",
        what_changed="The prior delay risk is no longer disclosed.",
        why_it_matters="The filing no longer identifies this exposure.",
        prior_quote=prior_text,
        current_quote="",
    )

    report = verify_diff_explanations(_risk_diff(candidate), [explanation])

    assert report.passed is True
    assert report.issues == []


def test_verifier_rejects_explanation_for_unknown_change_id() -> None:
    candidate = _candidate()
    explanation = _explanation(change_id="D-1A-999")

    report = verify_diff_explanations(_risk_diff(candidate), [explanation])

    assert report.passed is False
    assert any(issue.check == "quote" for issue in report.issues)


def test_verifier_normalizes_parenthesized_currency_numbers() -> None:
    source_text = "Operating losses of ($1,000) were reported."
    candidate = _candidate(current_text=source_text)
    explanation = _explanation(
        current_quote=source_text,
        what_changed="Operating losses reached ($1,000).",
        why_it_matters="Reported losses may continue.",
    )

    report = verify_diff_explanations(_risk_diff(candidate), [explanation])

    assert report.passed is True
    assert report.issues == []


def test_verifier_rejects_fabricated_quote_and_unsupported_number() -> None:
    candidate = _candidate()
    explanation = _explanation(
        current_quote="Tariff rates will increase by 10%.",
        what_changed="The filing describes a potential 15% tariff increase.",
    )

    report = verify_diff_explanations(_risk_diff(candidate), [explanation])

    assert report.passed is False
    assert {issue.check for issue in report.issues} == {"quote", "number"}


def test_verifier_requires_escalation_signal_for_escalated_direction() -> None:
    candidate = _candidate(
        change_type="modified",
        prior_text="Demand may decline.",
        current_text="Demand could decline.",
    )
    explanation = _explanation(
        direction="escalated",
        prior_quote="Demand may decline.",
        current_quote="Demand could decline.",
        what_changed="The disclosure was revised.",
        why_it_matters="The wording changed.",
    )

    report = verify_diff_explanations(_risk_diff(candidate), [explanation])

    assert [issue.check for issue in report.issues] == ["direction"]


def test_verifier_accepts_escalated_direction_with_diff_signal() -> None:
    candidate = _candidate(
        change_type="modified",
        prior_text="Demand may decline.",
        current_text="Demand will decline.",
        escalation_signals=["hedge 'may' replaced by 'will'"],
    )
    explanation = _explanation(
        direction="escalated",
        prior_quote="Demand may decline.",
        current_quote="Demand will decline.",
        what_changed="The risk is now stated more strongly.",
        why_it_matters="The disclosure expresses greater certainty.",
    )

    report = verify_diff_explanations(_risk_diff(candidate), [explanation])

    assert report.passed is True
    assert report.issues == []


def test_verifier_rejects_advisory_language() -> None:
    candidate = _candidate()
    explanation = _explanation(
        why_it_matters="Investors should buy before the filing moves the price."
    )

    report = verify_diff_explanations(_risk_diff(candidate), [explanation])

    assert report.passed is False
    assert report.issues[0].check == "advisory"
