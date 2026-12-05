from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
import re

from ..config import (
    DIFF_CHANGE_TYPE_WEIGHTS,
    DIFF_HEADING_MATCH_BOOST,
    DIFF_MATCH_THRESHOLD,
    DIFF_SCORE_WEIGHTS,
    DIFF_TOPIC_KEYWORDS,
)
from ..schemas.filing import (
    ChangeCandidate,
    FilingRecord,
    FilingSection,
    RiskDiff,
    SectionDiff,
)
from .sec_edgar import SECTION_TITLES

DEFAULT_DIFF_SECTIONS = ("1A", "7")
SUPPORTED_DIFF_SECTIONS = ("1A", "7", "1C", "7A")
_NUMBER_RE = re.compile(
    r"(?<!\d)(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?"
)
_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:['’][A-Za-z]+)?")
_PAGE_NUMBER_RE = re.compile(r"^(?:page\s*)?\d+(?:\s+of\s+\d+)?$", re.IGNORECASE)
_RISK_CATEGORY_RE = re.compile(
    r"^(?:risks?\s+(?:related|associated)\s+to|risks?\s+arising\s+from)\b",
    re.IGNORECASE,
)
_SUBSECTION_RE = re.compile(
    r"^(results of operations|liquidity and capital resources|"
    r"critical accounting estimates|business overview|"
    r"quantitative and qualitative disclosures about market risk)\b",
    re.IGNORECASE,
)
_HEDGE_REPLACEMENTS = {
    "may": {"has", "have", "will", "did", "is", "are"},
    "might": {"has", "have", "will", "did", "is", "are"},
    "could": {"has", "have", "will", "did", "is", "are"},
}
_INTENSIFIERS = {"material", "significant", "substantial"}
_CERTAINTY_PHRASES = (
    "we have experienced",
    "has disrupted",
    "have disrupted",
    "is required",
    "are required",
)
_QUOTE_TRANSLATION = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
    }
)


@dataclass(frozen=True, slots=True)
class _Unit:
    text: str
    heading: str | None
    normalized_text: str


def diff_filings(
    prior: FilingRecord,
    current: FilingRecord,
    *,
    section_ids: Sequence[str] = DEFAULT_DIFF_SECTIONS,
    match_threshold: float = DIFF_MATCH_THRESHOLD,
) -> RiskDiff:
    if prior.cik != current.cik:
        raise ValueError("Both filings must belong to the same CIK")
    if prior.filing_date >= current.filing_date:
        raise ValueError("The prior filing date must be earlier than the current date")
    if prior.accession_number == current.accession_number:
        raise ValueError("Cannot diff a filing against itself")
    if not 0 <= match_threshold <= 1:
        raise ValueError("match_threshold must be between 0 and 1")

    selected_sections = tuple(section_id.strip().upper() for section_id in section_ids)
    if not selected_sections:
        raise ValueError("At least one filing section must be selected")
    if len(set(selected_sections)) != len(selected_sections):
        raise ValueError("Filing section selection cannot contain duplicates")
    unsupported = set(selected_sections) - set(SUPPORTED_DIFF_SECTIONS)
    if unsupported:
        raise ValueError(
            "Unsupported filing section(s): " + ", ".join(sorted(unsupported))
        )

    prior_sections = _index_sections(prior.sections)
    current_sections = _index_sections(current.sections)
    section_diffs: list[SectionDiff] = []
    for section_id in selected_sections:
        prior_section = prior_sections.get(section_id)
        current_section = current_sections.get(section_id)
        if prior_section is None or current_section is None:
            missing = []
            if prior_section is None:
                missing.append("prior")
            if current_section is None:
                missing.append("current")
            section_diffs.append(
                SectionDiff(
                    section_id=section_id,
                    title=(
                        current_section.title
                        if current_section is not None
                        else prior_section.title
                        if prior_section is not None
                        else SECTION_TITLES[section_id]
                    ),
                    changes=[],
                    unchanged_count=0,
                    warning=(
                        f"Section {section_id} is missing from the "
                        f"{' and '.join(missing)} filing."
                    ),
                    prior_confidence=(
                        prior_section.confidence
                        if prior_section is not None
                        else None
                    ),
                    current_confidence=(
                        current_section.confidence
                        if current_section is not None
                        else None
                    ),
                    warnings=[
                        warning
                        for section in (prior_section, current_section)
                        if section is not None
                        for warning in section.warnings
                    ],
                )
            )
            continue
        section_diffs.append(
            diff_section(
                prior_section,
                current_section,
                match_threshold=match_threshold,
            )
        )

    return RiskDiff(
        cik=current.cik,
        company_name=current.company_name,
        prior_filing_date=prior.filing_date,
        current_filing_date=current.filing_date,
        prior_accession_number=prior.accession_number,
        current_accession_number=current.accession_number,
        prior_filing_url=prior.filing_url,
        current_filing_url=current.filing_url,
        sections=section_diffs,
    )


def diff_section(
    prior: FilingSection,
    current: FilingSection,
    *,
    match_threshold: float = DIFF_MATCH_THRESHOLD,
) -> SectionDiff:
    prior_id = prior.section_id.strip().upper()
    current_id = current.section_id.strip().upper()
    if prior_id != current_id:
        raise ValueError("Both sections must have the same section_id")
    if prior_id not in SUPPORTED_DIFF_SECTIONS:
        raise ValueError(f"Unsupported filing section: {prior_id}")
    if not 0 <= match_threshold <= 1:
        raise ValueError("match_threshold must be between 0 and 1")

    prior_units = _segment(prior)
    current_units = _segment(current)
    exact_pairs, fuzzy_pairs, unmatched_prior, unmatched_current = _match_units(
        prior_units,
        current_units,
        match_threshold=match_threshold,
    )

    candidate_data: list[dict[str, object]] = []
    unchanged_count = 0
    for prior_index, current_index in exact_pairs:
        old = prior_units[prior_index]
        new = current_units[current_index]
        if prior_index == current_index:
            unchanged_count += 1
            continue
        candidate_data.append(
            _candidate_data(
                section_id=prior_id,
                change_type="moved",
                prior=old,
                current=new,
                prior_position=prior_index,
                current_position=current_index,
                similarity=1.0,
                change_ratio=0.0,
                inserted_spans=[],
                deleted_spans=[],
                section_size=max(len(prior_units), len(current_units)),
            )
        )

    for prior_index, current_index, similarity in fuzzy_pairs:
        old = prior_units[prior_index]
        new = current_units[current_index]
        inserted, deleted, change_ratio = _word_changes(old.text, new.text)
        if not inserted and not deleted:
            unchanged_count += 1
            continue
        candidate_data.append(
            _candidate_data(
                section_id=prior_id,
                change_type="modified",
                prior=old,
                current=new,
                prior_position=prior_index,
                current_position=current_index,
                similarity=similarity,
                change_ratio=change_ratio,
                inserted_spans=inserted,
                deleted_spans=deleted,
                section_size=max(len(prior_units), len(current_units)),
            )
        )

    for prior_index in unmatched_prior:
        old = prior_units[prior_index]
        candidate_data.append(
            _candidate_data(
                section_id=prior_id,
                change_type="removed",
                prior=old,
                current=None,
                prior_position=prior_index,
                current_position=None,
                similarity=0.0,
                change_ratio=1.0,
                inserted_spans=[],
                deleted_spans=[old.text],
                section_size=len(prior_units),
            )
        )

    for current_index in unmatched_current:
        new = current_units[current_index]
        candidate_data.append(
            _candidate_data(
                section_id=prior_id,
                change_type="added",
                prior=None,
                current=new,
                prior_position=None,
                current_position=current_index,
                similarity=0.0,
                change_ratio=1.0,
                inserted_spans=[new.text],
                deleted_spans=[],
                section_size=len(current_units),
            )
        )

    candidate_data.sort(
        key=lambda item: (
            -int(item["materiality_score"]),
            _candidate_order(item),
            str(item["change_type"]),
            str(item["prior_text"]),
            str(item["current_text"]),
        )
    )
    changes = [
        ChangeCandidate(change_id=f"D-{prior_id}-{index:03d}", **item)
        for index, item in enumerate(candidate_data, start=1)
    ]
    return SectionDiff(
        section_id=prior_id,
        title=current.title or prior.title or SECTION_TITLES[prior_id],
        changes=changes,
        unchanged_count=unchanged_count,
        prior_confidence=prior.confidence,
        current_confidence=current.confidence,
        warnings=[*prior.warnings, *current.warnings],
    )


def _index_sections(sections: Sequence[FilingSection]) -> dict[str, FilingSection]:
    indexed: dict[str, FilingSection] = {}
    for section in sections:
        section_id = section.section_id.strip().upper()
        if section_id in indexed:
            raise ValueError(f"Filing contains duplicate Item {section_id} sections")
        indexed[section_id] = section
    return indexed


def _segment(section: FilingSection) -> list[_Unit]:
    section_id = section.section_id.strip().upper()
    paragraphs = _paragraphs(section.text, section_id)
    if section_id == "1A":
        return _segment_risk_factors(paragraphs)
    return _segment_paragraphs(paragraphs, section_id)


def _paragraphs(text: str, section_id: str) -> list[str]:
    paragraphs: list[str] = []
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line or line.lower() == "table of contents":
            continue
        if _PAGE_NUMBER_RE.fullmatch(line):
            continue
        if section_id in {"7", "7A"} and _is_table_row(raw_line, line):
            continue
        paragraphs.append(line)
    return paragraphs


def _is_table_row(raw_line: str, line: str) -> bool:
    numeric_fields = re.findall(
        r"(?<![A-Za-z])\$?-?\d[\d,]*(?:\.\d+)?%?(?![A-Za-z])",
        line,
    )
    alphabetic_characters = sum(character.isalpha() for character in line)
    has_columns = "\t" in raw_line or re.search(r"\s{2,}", raw_line) is not None
    return (
        has_columns
        and len(numeric_fields) >= 2
        or (
            len(numeric_fields) >= 3
            and len(numeric_fields) >= max(1, alphabetic_characters // 12)
        )
    )


def _segment_risk_factors(paragraphs: list[str]) -> list[_Unit]:
    units: list[_Unit] = []
    category: str | None = None
    heading: str | None = None
    content: list[str] = []
    found_risk_heading = False

    def flush() -> None:
        nonlocal heading, content
        if content:
            unit_text = " ".join(content)
            unit_heading = (
                f"{category}: {heading}" if category and heading else heading or category
            )
            units.append(_make_unit(unit_text, unit_heading))
        heading = None
        content = []

    for paragraph in paragraphs:
        if _RISK_CATEGORY_RE.match(paragraph):
            flush()
            category = paragraph
            continue
        if _looks_like_heading(paragraph):
            flush()
            heading = paragraph.strip("*# ")
            content = [paragraph]
            found_risk_heading = True
        elif heading is not None:
            content.append(paragraph)
        else:
            unit_heading = category
            units.append(_make_unit(paragraph, unit_heading))
    flush()

    if not found_risk_heading:
        return [
            _make_unit(paragraph, None)
            for paragraph in paragraphs
            if not _RISK_CATEGORY_RE.match(paragraph)
        ]
    return units


def _segment_paragraphs(paragraphs: list[str], section_id: str) -> list[_Unit]:
    units: list[_Unit] = []
    subsection: str | None = None
    for paragraph in paragraphs:
        if section_id in {"7", "7A"}:
            match = _SUBSECTION_RE.match(paragraph)
            if match:
                subsection = match.group(1)
                continue
        units.append(_make_unit(paragraph, subsection))
    return units


def _looks_like_heading(text: str) -> bool:
    plain_text = text.strip("*# ").strip()
    if not plain_text or len(plain_text) > 180 or len(_WORD_RE.findall(plain_text)) > 30:
        return False
    return not re.search(r"[.!?;:]$", plain_text)


def _make_unit(text: str, heading: str | None) -> _Unit:
    return _Unit(
        text=text,
        heading=heading,
        normalized_text=_normalize(text),
    )


def _normalize(text: str) -> str:
    cleaned_lines = []
    for raw_line in text.translate(_QUOTE_TRANSLATION).splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line or line.lower() == "table of contents":
            continue
        if _PAGE_NUMBER_RE.fullmatch(line):
            continue
        cleaned_lines.append(line)
    normalized = " ".join(cleaned_lines).lower()
    normalized = _NUMBER_RE.sub(" number ", normalized)
    normalized = re.sub(r"[^\w\s]", " ", normalized)
    return re.sub(r"\s+", " ", normalized).strip()


def _match_units(
    prior: list[_Unit],
    current: list[_Unit],
    *,
    match_threshold: float,
) -> tuple[
    list[tuple[int, int]],
    list[tuple[int, int, float]],
    list[int],
    list[int],
]:
    current_by_text: dict[str, deque[int]] = defaultdict(deque)
    for index, unit in enumerate(current):
        current_by_text[unit.normalized_text].append(index)

    exact_pairs: list[tuple[int, int]] = []
    matched_prior: set[int] = set()
    matched_current: set[int] = set()
    for prior_index, unit in enumerate(prior):
        matches = current_by_text.get(unit.normalized_text)
        while matches and matches[0] in matched_current:
            matches.popleft()
        if matches:
            current_index = matches.popleft()
            exact_pairs.append((prior_index, current_index))
            matched_prior.add(prior_index)
            matched_current.add(current_index)

    possible_matches: list[tuple[float, int, int]] = []
    for prior_index, old in enumerate(prior):
        if prior_index in matched_prior:
            continue
        for current_index, new in enumerate(current):
            if current_index in matched_current:
                continue
            similarity = _token_set_similarity(
                old.normalized_text,
                new.normalized_text,
            )
            if (
                old.heading
                and new.heading
                and _normalize(old.heading) == _normalize(new.heading)
            ):
                similarity = min(1.0, similarity + DIFF_HEADING_MATCH_BOOST)
            if similarity >= match_threshold:
                possible_matches.append((similarity, prior_index, current_index))

    possible_matches.sort(key=lambda match: (-match[0], match[1], match[2]))
    fuzzy_pairs: list[tuple[int, int, float]] = []
    for similarity, prior_index, current_index in possible_matches:
        if prior_index in matched_prior or current_index in matched_current:
            continue
        fuzzy_pairs.append((prior_index, current_index, similarity))
        matched_prior.add(prior_index)
        matched_current.add(current_index)

    return (
        exact_pairs,
        fuzzy_pairs,
        [index for index in range(len(prior)) if index not in matched_prior],
        [index for index in range(len(current)) if index not in matched_current],
    )


def _token_set_similarity(left: str, right: str) -> float:
    left_tokens = set(left.split())
    right_tokens = set(right.split())
    if not left_tokens and not right_tokens:
        return 1.0
    common = sorted(left_tokens & right_tokens)
    left_only = sorted(left_tokens - right_tokens)
    right_only = sorted(right_tokens - left_tokens)
    common_text = " ".join(common)
    left_text = " ".join(common + left_only)
    right_text = " ".join(common + right_only)
    comparisons = (
        _sequence_similarity(common_text, left_text),
        _sequence_similarity(common_text, right_text),
        _sequence_similarity(left_text, right_text),
    )
    return max(comparisons)


def _sequence_similarity(left: str, right: str) -> float:
    if not left and not right:
        return 1.0
    return SequenceMatcher(None, left, right, autojunk=False).ratio()


def _word_changes(
    prior_text: str,
    current_text: str,
) -> tuple[list[str], list[str], float]:
    prior_words = _WORD_RE.findall(prior_text)
    current_words = _WORD_RE.findall(current_text)
    matcher = SequenceMatcher(None, prior_words, current_words, autojunk=False)
    inserted: list[str] = []
    deleted: list[str] = []
    changed_words = 0
    for operation, prior_start, prior_end, current_start, current_end in matcher.get_opcodes():
        if operation in {"delete", "replace"}:
            span = " ".join(prior_words[prior_start:prior_end])
            if span:
                deleted.append(span)
                changed_words += prior_end - prior_start
        if operation in {"insert", "replace"}:
            span = " ".join(current_words[current_start:current_end])
            if span:
                inserted.append(span)
                changed_words += current_end - current_start
    denominator = max(len(prior_words), len(current_words), 1)
    return inserted, deleted, min(1.0, changed_words / denominator)


def _candidate_data(
    *,
    section_id: str,
    change_type: str,
    prior: _Unit | None,
    current: _Unit | None,
    prior_position: int | None,
    current_position: int | None,
    similarity: float,
    change_ratio: float,
    inserted_spans: list[str],
    deleted_spans: list[str],
    section_size: int,
) -> dict[str, object]:
    prior_text = prior.text if prior is not None else ""
    current_text = current.text if current is not None else ""
    signals = (
        _escalation_signals(prior_text, current_text, deleted_spans, inserted_spans)
        if change_type == "modified"
        else []
    )
    changed_words = sum(
        len(_WORD_RE.findall(span)) for span in (*inserted_spans, *deleted_spans)
    )
    text = f"{prior_text} {current_text}".lower()
    keyword_found = any(
        re.search(rf"\b{re.escape(keyword)}s?\b", text, re.IGNORECASE)
        for keyword in DIFF_TOPIC_KEYWORDS
    )
    type_weight = DIFF_CHANGE_TYPE_WEIGHTS[change_type]
    type_points = (
        type_weight * change_ratio if change_type == "modified" else type_weight
    )
    size_points = min(
        DIFF_SCORE_WEIGHTS["size"],
        DIFF_SCORE_WEIGHTS["size"] * changed_words / 20,
    )
    if change_type == "removed":
        position, position_count = prior_position, section_size
    elif change_type == "moved":
        position = min(
            value for value in (prior_position, current_position) if value is not None
        )
        position_count = section_size
    else:
        position, position_count = current_position, section_size
    position_points = _position_points(position, position_count)
    materiality_score = round(
        type_points
        + (DIFF_SCORE_WEIGHTS["escalation"] if signals else 0)
        + (DIFF_SCORE_WEIGHTS["topic"] if keyword_found else 0)
        + size_points
        + position_points
    )

    return {
        "section_id": section_id,
        "change_type": change_type,
        "prior_heading": prior.heading if prior is not None else None,
        "current_heading": current.heading if current is not None else None,
        "prior_text": prior_text,
        "current_text": current_text,
        "inserted_spans": inserted_spans,
        "deleted_spans": deleted_spans,
        "similarity_score": similarity,
        "change_ratio": change_ratio,
        "materiality_score": min(100, materiality_score),
        "escalation_signals": signals,
        "prior_position": prior_position,
        "current_position": current_position,
    }


def _position_points(position: int | None, section_size: int) -> float:
    if position is None:
        return 0
    if section_size <= 1:
        return DIFF_SCORE_WEIGHTS["position"]
    return DIFF_SCORE_WEIGHTS["position"] * (
        1 - position / (section_size - 1)
    )


def _candidate_order(candidate: dict[str, object]) -> int:
    positions = [
        position
        for position in (
            candidate["prior_position"],
            candidate["current_position"],
        )
        if isinstance(position, int)
    ]
    return min(positions, default=0)


def _escalation_signals(
    prior_text: str,
    current_text: str,
    deleted_spans: list[str],
    inserted_spans: list[str],
) -> list[str]:
    deleted_words = {
        word.lower()
        for span in deleted_spans
        for word in _WORD_RE.findall(span)
    }
    inserted_words = {
        word.lower()
        for span in inserted_spans
        for word in _WORD_RE.findall(span)
    }
    signals = []
    for hedge, replacements in _HEDGE_REPLACEMENTS.items():
        if hedge in deleted_words and replacements & inserted_words:
            replacement = sorted(replacements & inserted_words)[0]
            signals.append(f"hedge '{hedge}' replaced by '{replacement}'")

    prior_lower = prior_text.lower()
    inserted_lower = " ".join(inserted_spans).lower()
    for phrase in _CERTAINTY_PHRASES:
        if phrase in inserted_lower and phrase not in prior_lower:
            signals.append(f"added certainty phrase '{phrase}'")

    signals.extend(
        f"added intensifier '{word}'"
        for word in sorted(inserted_words & _INTENSIFIERS)
    )
    return signals
