from __future__ import annotations

from datetime import date
import os
from pathlib import Path

import pytest

from redline.data.edgar_provider import EdgarToolsFilingProvider


class FakeSection:
    def __init__(
        self,
        text: str,
        *,
        confidence: float = 0.95,
        warnings: tuple[str, ...] = (),
    ) -> None:
        self._text = text
        self.confidence = confidence
        self.warnings = warnings

    def text(self) -> str:
        return self._text


class FakeTenK:
    def __init__(self, sections: dict[str, FakeSection]) -> None:
        self.sections = sections

    def section(self, item_or_part: str) -> FakeSection | None:
        return self.sections.get(item_or_part)


class FakeFiling:
    cik = 320193
    company = "Example Corp"
    form = "10-K"

    def __init__(
        self,
        accession_no: str,
        filing_date: str,
        sections: dict[str, FakeSection],
    ) -> None:
        self.accession_no = accession_no
        self.filing_date = date.fromisoformat(filing_date)
        self.filing_url = (
            "https://www.sec.gov/Archives/edgar/data/320193/"
            f"{accession_no.replace('-', '')}/annual.htm"
        )
        self._tenk = FakeTenK(sections)

    def obj(self) -> FakeTenK:
        return self._tenk


class FakeFilings:
    def __init__(self, filings: list[FakeFiling]) -> None:
        self._filings = filings

    def latest(self, n: int) -> list[FakeFiling]:
        assert n == 2
        return self._filings


class FakeCompany:
    def __init__(self, filings: list[FakeFiling]) -> None:
        self._filings = filings

    def get_filings(self, *, form: str, amendments: bool) -> FakeFilings:
        assert form == "10-K"
        assert amendments is False
        return FakeFilings(self._filings)


def _sample_filing_pair() -> tuple[FakeFiling, FakeFiling]:
    prior = FakeFiling(
        "0000320193-25-000001",
        "2025-02-01",
        {
            "Item 1A": FakeSection("Prior risk disclosure."),
            "Item 7": FakeSection(
                "Prior MD&A.",
                confidence=0.65,
                warnings=("Section found by fallback detector.",),
            ),
        },
    )
    current = FakeFiling(
        "0000320193-26-000001",
        "2026-02-01",
        {
            "Item 1A": FakeSection("Current risk disclosure."),
            "Item 7": FakeSection("Current MD&A."),
        },
    )
    return prior, current


def test_edgar_provider_fetches_two_non_amended_filings_and_sections(
    temp_dir,
    monkeypatch,
) -> None:
    prior, current = _sample_filing_pair()
    identity_calls: list[str] = []
    company_calls: list[str] = []

    def company_factory(ticker: str) -> FakeCompany:
        company_calls.append(ticker)
        return FakeCompany([current, prior])

    provider = EdgarToolsFilingProvider(
        "analyst@example.edu",
        temp_dir / "redline-data",
        company_factory=company_factory,
        identity_setter=identity_calls.append,
    )
    monkeypatch.setenv("EDGAR_LOCAL_DATA_DIR", "/previous/outside/path")
    monkeypatch.setenv("EDGAR_CACHE_DIR", "/previous/outside/cache")

    result_prior, result_current = provider.latest_two_10ks("aapl")

    assert result_prior.accession_number == prior.accession_no
    assert result_current.accession_number == current.accession_no
    assert result_prior.cik == "0000320193"
    assert result_prior.sections[1].confidence == 0.65
    assert result_prior.sections[1].warnings == [
        "Section found by fallback detector.",
        "Section extraction confidence is low (0.65).",
    ]
    assert company_calls == ["AAPL"]
    assert identity_calls == ["Redline analyst@example.edu"]
    assert Path(os.environ["EDGAR_LOCAL_DATA_DIR"]) == (
        temp_dir / "redline-data" / "edgar-data"
    ).resolve()
    assert Path(os.environ["EDGAR_CACHE_DIR"]) == (
        temp_dir / "redline-data" / "edgar-cache"
    ).resolve()


def test_edgar_provider_rejects_fewer_than_two_filings(temp_dir) -> None:
    prior, _ = _sample_filing_pair()
    provider = EdgarToolsFilingProvider(
        "analyst@example.edu",
        temp_dir / "redline-data",
        company_factory=lambda ticker: FakeCompany([prior]),
        identity_setter=lambda identity: None,
    )

    with pytest.raises(LookupError, match="Fewer than two 10-K"):
        provider.latest_two_10ks("AAPL")


def test_edgar_provider_rejects_invalid_contact_email(temp_dir) -> None:
    with pytest.raises(ValueError, match="SEC_IDENTITY_EMAIL"):
        EdgarToolsFilingProvider(
            "not-an-email",
            temp_dir / "redline-data",
            company_factory=lambda ticker: FakeCompany([]),
            identity_setter=lambda identity: None,
        )
