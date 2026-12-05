from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol
from urllib.parse import quote

from ..schemas.filing import FilingRecord

_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
_ARCHIVES_URL = "https://www.sec.gov/Archives/edgar/data"


class _Response(Protocol):
    def raise_for_status(self) -> None: ...

    def json(self) -> object: ...


class _Session(Protocol):
    def get(
        self, url: str, *, headers: Mapping[str, str], timeout: float
    ) -> _Response: ...


class SecEdgarClient:
    def __init__(
        self,
        user_agent: str,
        *,
        session: _Session | None = None,
        timeout: float = 15.0,
    ) -> None:
        if not user_agent.strip():
            raise ValueError("A contact-bearing SEC_USER_AGENT is required")
        if timeout <= 0:
            raise ValueError("timeout must be greater than zero")

        if session is None:
            import requests

            session = requests.Session()

        self._user_agent = user_agent.strip()
        self._session = session
        self._timeout = timeout

    def latest_10k(self, cik: str) -> FilingRecord:
        normalized_cik = self._normalize_cik(cik)
        payload = self._get_json(
            _SUBMISSIONS_URL.format(cik=normalized_cik)
        )
        company_name = payload.get("name")
        filings = payload.get("filings")
        recent = filings.get("recent") if isinstance(filings, Mapping) else None
        if not isinstance(recent, Mapping):
            raise ValueError("SEC submissions response has no recent filings")

        forms = recent.get("form")
        if not isinstance(forms, list) or not all(
            isinstance(form, str) for form in forms
        ):
            raise ValueError("SEC submissions response has invalid filing forms")
        try:
            filing_index = forms.index("10-K")
        except ValueError as exc:
            raise LookupError(f"No recent 10-K found for CIK {normalized_cik}") from exc

        accession_number = self._filing_value(
            recent, "accessionNumber", filing_index
        )
        filing_date = self._filing_value(recent, "filingDate", filing_index)
        primary_document = self._filing_value(
            recent, "primaryDocument", filing_index
        )
        accession_path = accession_number.replace("-", "")
        cik_path = str(int(normalized_cik))
        filing_url = (
            f"{_ARCHIVES_URL}/{cik_path}/{accession_path}/"
            f"{quote(primary_document, safe='/')}"
        )

        return FilingRecord(
            cik=normalized_cik,
            company_name=company_name,
            filing_date=filing_date,
            accession_number=accession_number,
            filing_url=filing_url,
            sections=[],
        )

    def _get_json(self, url: str) -> Mapping[str, object]:
        response = self._session.get(
            url,
            headers={"User-Agent": self._user_agent},
            timeout=self._timeout,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, Mapping):
            raise ValueError("SEC returned a non-object JSON response")
        return payload

    @staticmethod
    def _filing_value(
        recent: Mapping[str, object], key: str, index: int
    ) -> str:
        values = recent.get(key)
        if (
            not isinstance(values, list)
            or index >= len(values)
            or not isinstance(values[index], str)
        ):
            raise ValueError(f"SEC submissions response has invalid {key}")
        return values[index]

    @staticmethod
    def _normalize_cik(cik: str) -> str:
        value = cik.strip()
        if not value.isdigit() or not 1 <= int(value) <= 9_999_999_999:
            raise ValueError("CIK must contain between 1 and 10 digits and be nonzero")
        return f"{int(value):010d}"
