from __future__ import annotations

import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from redline.config import Settings
from redline.schemas import FilingRecord, FilingSection


@pytest.fixture
def settings() -> Settings:
    return Settings.from_env(
        {
            "GEMINI_API_KEY": "test-api-key",
            "GEMINI_MODEL": "test-model",
            "SEC_IDENTITY_EMAIL": "test@example.com",
            "SEC_USER_AGENT": "Redline Tests (contact: test@example.com)",
        }
    )


@pytest.fixture
def filing() -> FilingRecord:
    return FilingRecord(
        cik="0000123456",
        company_name="Example Corp",
        filing_date="2026-03-01",
        accession_number="0000123456-26-000001",
        filing_url="https://www.sec.gov/Archives/example.htm",
        sections=[
            FilingSection(
                section_id="1A",
                title="Risk Factors",
                text="The company is exposed to market risk.",
            ),
            FilingSection(
                section_id="7",
                title="Management's Discussion and Analysis",
                text="Revenue increased during the period.",
            ),
        ],
    )


@pytest.fixture
def temp_dir() -> Iterator[Path]:
    with tempfile.TemporaryDirectory(
        prefix=".redline-test-",
        dir=Path.cwd(),
    ) as directory:
        yield Path(directory)
