from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from datetime import date, datetime
import os
from pathlib import Path
import re
from typing import Protocol, cast

from ..schemas.filing import FilingRecord, FilingSection
from .filing_cache import normalize_ticker, resolve_project_local_path
from .sec_edgar import SECTION_TITLES
from .text_diff import SUPPORTED_DIFF_SECTIONS

# Sections the research pipeline reads: Item 1 (Business) plus the diffable ones.
FETCHABLE_SECTIONS = ("1", *SUPPORTED_DIFF_SECTIONS)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class _EdgarSection(Protocol):
    confidence: float
    warnings: Sequence[str]

    def text(self) -> str: ...


class _TenK(Protocol):
    def section(self, item_or_part: str) -> _EdgarSection | None: ...


class _EdgarFiling(Protocol):
    cik: int | str
    company: str
    form: str
    filing_date: date | datetime | str
    accession_no: str
    filing_url: str

    def obj(self) -> _TenK: ...


class _FilingCollection(Protocol):
    def latest(self, n: int = 1) -> object: ...


class _Company(Protocol):
    def get_filings(
        self,
        *,
        form: str,
        amendments: bool,
    ) -> _FilingCollection: ...


class EdgarToolsFilingProvider:
    def __init__(
        self,
        identity_email: str,
        data_dir: Path,
        *,
        company_factory: Callable[[str], _Company] | None = None,
        identity_setter: Callable[[str], None] | None = None,
    ) -> None:
        normalized_email = identity_email.strip()
        if not _EMAIL_RE.fullmatch(normalized_email):
            raise ValueError("SEC_IDENTITY_EMAIL must be a valid contact email")
        self._identity_email = normalized_email
        self._data_dir = resolve_project_local_path(data_dir)
        self._company_factory = company_factory
        self._identity_setter = identity_setter

    def latest_two_10ks(
        self,
        ticker: str,
        *,
        section_ids: Sequence[str] = SUPPORTED_DIFF_SECTIONS,
    ) -> tuple[FilingRecord, FilingRecord]:
        normalized_ticker = normalize_ticker(ticker)
        selected_sections = _validate_sections(section_ids)
        self._configure_local_storage()
        company_factory, identity_setter = self._get_edgartools()
        identity_setter(f"Redline {self._identity_email}")

        company = company_factory(normalized_ticker)
        filings = company.get_filings(form="10-K", amendments=False).latest(2)
        filing_objects = _as_filing_list(filings)
        if len(filing_objects) < 2:
            raise LookupError(
                f"Fewer than two 10-K filings are available for {normalized_ticker}"
            )

        records = [
            self._to_filing_record(filing, selected_sections)
            for filing in filing_objects
        ]
        records.sort(key=lambda filing: (filing.filing_date, filing.accession_number))
        prior, current = records[-2:]
        if prior.filing_date >= current.filing_date:
            raise ValueError(
                f"SEC returned filings without distinct increasing dates for "
                f"{normalized_ticker}"
            )
        return prior, current

    def _configure_local_storage(self) -> None:
        edgar_data_dir = resolve_project_local_path(self._data_dir / "edgar-data")
        edgar_cache_dir = resolve_project_local_path(self._data_dir / "edgar-cache")
        os.environ["EDGAR_LOCAL_DATA_DIR"] = str(edgar_data_dir)
        os.environ["EDGAR_CACHE_DIR"] = str(edgar_cache_dir)

    def _get_edgartools(
        self,
    ) -> tuple[Callable[[str], _Company], Callable[[str], None]]:
        if self._company_factory is not None and self._identity_setter is not None:
            return self._company_factory, self._identity_setter

        from edgar import Company, set_identity

        return (
            self._company_factory
            if self._company_factory is not None
            else Company,
            self._identity_setter
            if self._identity_setter is not None
            else set_identity,
        )

    @staticmethod
    def _to_filing_record(
        filing: _EdgarFiling,
        section_ids: Sequence[str],
    ) -> FilingRecord:
        cik_value = str(filing.cik).strip()
        if not cik_value.isdigit():
            raise ValueError("edgartools returned an invalid CIK")
        cik = f"{int(cik_value):010d}"
        sections = []
        tenk = filing.obj()
        for section_id in section_ids:
            section = tenk.section(f"Item {section_id}")
            if section is None:
                continue
            text = section.text()
            if not isinstance(text, str):
                raise TypeError(f"edgartools returned invalid text for Item {section_id}")
            if not text.strip():
                continue
            confidence = section.confidence
            warnings = [warning for warning in section.warnings if warning.strip()]
            if confidence < 0.8:
                warnings.append(
                    f"Section extraction confidence is low ({confidence:.2f})."
                )
            sections.append(
                FilingSection(
                    section_id=section_id,
                    title=SECTION_TITLES[section_id],
                    text=text,
                    confidence=confidence,
                    warnings=warnings,
                )
            )

        return FilingRecord(
            cik=cik,
            company_name=filing.company,
            form=filing.form,
            filing_date=filing.filing_date,
            accession_number=filing.accession_no,
            filing_url=filing.filing_url,
            sections=sections,
        )


def _validate_sections(section_ids: Sequence[str]) -> tuple[str, ...]:
    selected = tuple(section_id.strip().upper() for section_id in section_ids)
    if not selected:
        raise ValueError("At least one filing section must be selected")
    if len(set(selected)) != len(selected):
        raise ValueError("Filing section selection cannot contain duplicates")
    unsupported = set(selected) - set(FETCHABLE_SECTIONS)
    if unsupported:
        raise ValueError(
            "Unsupported filing section(s): " + ", ".join(sorted(unsupported))
        )
    return selected


def _as_filing_list(value: object) -> list[_EdgarFiling]:
    if _is_filing(value):
        return [cast(_EdgarFiling, value)]
    if isinstance(value, Iterable) and not isinstance(value, (str, bytes)):
        filings = list(value)
    else:
        filings = [value]
    if not all(_is_filing(filing) for filing in filings):
        raise TypeError("edgartools returned an invalid latest-filings result")
    return [cast(_EdgarFiling, filing) for filing in filings]


def _is_filing(value: object) -> bool:
    return all(
        hasattr(value, name)
        for name in (
            "cik",
            "company",
            "form",
            "filing_date",
            "accession_no",
            "obj",
        )
    )
