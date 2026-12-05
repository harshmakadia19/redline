from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
import re
from typing import Literal

from ..schemas.filing import (
    ChangeCandidate,
    ChangeExplanation,
    DiffAuditIssue,
    DiffAuditReport,
    RiskDiff,
)

_NUMBER_RE = re.compile(
    r"(?<!\d)(?:\(\$?-?\d[\d,]*(?:\.\d+)?%?\)|"
    r"\$?-?\d[\d,]*(?:\.\d+)?%?)(?![A-Za-z\d])"
)
_ADVISORY_RE = re.compile(
    r"\b(?:buy|sell|hold|undervalued|overvalued|should|"
    r"price\s+targets?|we\s+recommend|consider\s+buying)\b",
    re.IGNORECASE,
)


def verify_diff_explanations(
    risk_diff: RiskDiff,
    explanations: Sequence[ChangeExplanation],
) -> DiffAuditReport:
    candidates = _index_candidates(risk_diff)
    issues: list[DiffAuditIssue] = []
    seen_change_ids: set[str] = set()

    for explanation in explanations:
        candidate = candidates.get(explanation.change_id)
        if explanation.change_id in seen_change_ids:
            _append_issue(
                issues,
                explanation.change_id,
                "quote",
                "blocker",
                "The same change has more than one explanation.",
                "Keep one explanation for this change ID.",
            )
        seen_change_ids.add(explanation.change_id)

        if candidate is None:
            _append_issue(
                issues,
                explanation.change_id,
                "quote",
                "blocker",
                "The explanation references a change ID absent from RiskDiff.",
                "Use the ID of an existing diff candidate.",
            )
        else:
            _verify_quotes(candidate, explanation, issues)
            _verify_direction(candidate, explanation, issues)
            _verify_numbers(candidate, explanation, issues)

        _verify_advisory_language(explanation, issues)

    return DiffAuditReport(passed=not issues, issues=issues)


def _index_candidates(risk_diff: RiskDiff) -> dict[str, ChangeCandidate]:
    candidates: dict[str, ChangeCandidate] = {}
    for section in risk_diff.sections:
        for candidate in section.changes:
            if candidate.change_id in candidates:
                raise ValueError(
                    f"RiskDiff contains duplicate change ID {candidate.change_id}"
                )
            candidates[candidate.change_id] = candidate
    return candidates


def _verify_quotes(
    candidate: ChangeCandidate,
    explanation: ChangeExplanation,
    issues: list[DiffAuditIssue],
) -> None:
    required_quotes = (
        ("prior", explanation.prior_quote, candidate.prior_text),
        ("current", explanation.current_quote, candidate.current_text),
    )
    for filing_side, quote, source_text in required_quotes:
        source_required = bool(source_text)
        grounded = bool(quote.strip()) and _normalize_whitespace(
            quote
        ) in _normalize_whitespace(source_text)
        if source_required and not grounded:
            _append_issue(
                issues,
                candidate.change_id,
                "quote",
                "blocker",
                f"The {filing_side} quote is missing or is not an exact source substring.",
                f"Quote an exact passage from the {filing_side} filing.",
            )
        elif not source_required and quote.strip():
            _append_issue(
                issues,
                candidate.change_id,
                "quote",
                "blocker",
                f"A {filing_side} quote was supplied although that filing has no source text for this change.",
                f"Leave the {filing_side} quote empty for this change type.",
            )


def _verify_direction(
    candidate: ChangeCandidate,
    explanation: ChangeExplanation,
    issues: list[DiffAuditIssue],
) -> None:
    valid_direction = {
        "added": explanation.direction == "new",
        "removed": explanation.direction == "removed",
        "modified": explanation.direction
        in {"escalated", "softened", "reworded"},
        "moved": explanation.direction == "reworded",
    }[candidate.change_type]
    if explanation.direction == "escalated":
        valid_direction = valid_direction and bool(candidate.escalation_signals)

    if not valid_direction:
        _append_issue(
            issues,
            candidate.change_id,
            "direction",
            "major",
            f"Direction '{explanation.direction}' is inconsistent with "
            f"change type '{candidate.change_type}' or its escalation signals.",
            "Choose a direction supported by the deterministic diff and escalation signals.",
        )


def _verify_numbers(
    candidate: ChangeCandidate,
    explanation: ChangeExplanation,
    issues: list[DiffAuditIssue],
) -> None:
    explanation_text = f"{explanation.what_changed} {explanation.why_it_matters}"
    cited_text = f"{explanation.prior_quote} {explanation.current_quote}"
    supported_numbers = _number_tokens(cited_text)
    unsupported_numbers = sorted(_number_tokens(explanation_text) - supported_numbers)
    if unsupported_numbers:
        rendered = ", ".join(unsupported_numbers)
        _append_issue(
            issues,
            candidate.change_id,
            "number",
            "blocker",
            f"Numbers {rendered} do not appear in either cited quote.",
            "Remove unsupported numbers or cite a source quote containing them.",
        )


def _verify_advisory_language(
    explanation: ChangeExplanation,
    issues: list[DiffAuditIssue],
) -> None:
    text = " ".join(
        (
            explanation.headline,
            explanation.what_changed,
            explanation.why_it_matters,
        )
    )
    match = _ADVISORY_RE.search(text)
    if match:
        _append_issue(
            issues,
            explanation.change_id,
            "advisory",
            "blocker",
            f"Advisory language is prohibited: {match.group(0)!r}.",
            "Describe the disclosure change without recommending an investment action.",
        )


def _number_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for match in _NUMBER_RE.finditer(text):
        raw = match.group(0)
        is_percent = "%" in raw
        is_parenthesized = raw.startswith("(")
        number = raw.rstrip(")%").replace("$", "").replace(",", "").lstrip("(")
        if is_parenthesized:
            number = f"-{number}"
        normalized = format(Decimal(number).normalize(), "f")
        if normalized in {"-0", ""}:
            normalized = "0"
        tokens.add(f"{normalized}%" if is_percent else normalized)
    return tokens


def _normalize_whitespace(text: str) -> str:
    return " ".join(text.split())


def _append_issue(
    issues: list[DiffAuditIssue],
    change_id: str,
    check: Literal["quote", "number", "direction", "advisory"],
    severity: Literal["blocker", "major", "minor"],
    reason: str,
    fix_instruction: str,
) -> None:
    issues.append(
        DiffAuditIssue(
            change_id=change_id,
            check=check,
            severity=severity,
            reason=reason,
            fix_instruction=fix_instruction,
        )
    )
