from pathlib import Path

import pytest

from redline.data.filing_cache import FilingCache
from redline.schemas.filing import FilingRecord, FilingSection


def _filing(
    filing_date: str,
    accession_number: str,
    section_text: str,
) -> FilingRecord:
    return FilingRecord(
        cik="0000123456",
        company_name="Example Corp",
        filing_date=filing_date,
        accession_number=accession_number,
        filing_url=(
            "https://www.sec.gov/Archives/edgar/data/123456/"
            f"{accession_number.replace('-', '')}/annual.htm"
        ),
        sections=[
            FilingSection(
                section_id="1A",
                title="Risk Factors",
                text=section_text,
                confidence=0.95,
                warnings=["Extracted from the filing table of contents."],
            )
        ],
    )


def test_filing_cache_round_trips_latest_pair_inside_configured_directory(
    temp_dir: Path,
) -> None:
    prior = _filing("2025-02-01", "0000123456-25-000001", "Prior risk.")
    current = _filing("2026-02-01", "0000123456-26-000001", "Current risk.")
    cache = FilingCache(temp_dir / "redline-data")

    cache.store_latest_pair(" aapl ", prior, current)
    loaded_prior, loaded_current = cache.load_latest_pair("AAPL")

    assert loaded_prior == prior
    assert loaded_current == current
    assert (
        temp_dir
        / "redline-data"
        / "cache"
        / "0000123456"
        / prior.accession_number
        / "filing.json"
    ).is_file()
    assert (
        temp_dir / "redline-data" / "cache" / "by_ticker" / "AAPL.json"
    ).is_file()


def test_filing_cache_reports_missing_pair_without_network_fallback(
    temp_dir: Path,
) -> None:
    cache = FilingCache(temp_dir / "redline-data")

    with pytest.raises(LookupError, match="No cached 10-K pair"):
        cache.load_latest_pair("AAPL")


def test_filing_cache_rejects_paths_outside_repository() -> None:
    with pytest.raises(ValueError, match="inside the repository"):
        FilingCache(Path("/tmp/redline-data"))


def test_filing_cache_rejects_path_like_tickers_before_writing(
    temp_dir: Path,
) -> None:
    prior = _filing("2025-02-01", "0000123456-25-000001", "Prior risk.")
    current = _filing("2026-02-01", "0000123456-26-000001", "Current risk.")
    cache = FilingCache(temp_dir / "redline-data")

    with pytest.raises(ValueError, match="Ticker must"):
        cache.store_latest_pair("../AAPL", prior, current)

    assert not (temp_dir / "redline-data").exists()
