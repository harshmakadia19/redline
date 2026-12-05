from __future__ import annotations

from collections.abc import Mapping
from html.parser import HTMLParser
import re
from typing import Protocol
from urllib.parse import quote

from ..schemas.filing import FilingRecord, FilingSection

_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
_ARCHIVES_URL = "https://www.sec.gov/Archives/edgar/data"
_SECTION_TITLES = {
    "1": "Business",
    "1A": "Risk Factors",
    "1B": "Unresolved Staff Comments",
    "1C": "Cybersecurity",
    "2": "Properties",
    "3": "Legal Proceedings",
    "4": "Mine Safety Disclosures",
    "5": "Market for Registrant's Common Equity",
    "6": "Reserved",
    "7": "Management's Discussion and Analysis",
    "7A": "Quantitative and Qualitative Disclosures About Market Risk",
    "8": "Financial Statements and Supplementary Data",
    "9": "Changes in and Disagreements with Accountants",
    "9A": "Controls and Procedures",
    "9B": "Other Information",
    "9C": "Disclosure Regarding Foreign Jurisdictions",
    "10": "Directors, Executive Officers and Corporate Governance",
    "11": "Executive Compensation",
    "12": "Security Ownership",
    "13": "Certain Relationships and Related Transactions",
    "14": "Principal Accountant Fees and Services",
    "15": "Exhibits and Financial Statement Schedules",
    "16": "Form 10-K Summary",
}
_ITEM_HEADING = re.compile(
    r"(?im)^item[ \t]+(?P<section>\d{1,2}[a-c]?)[ \t]*[.)-]?[ \t]*"
    r"(?P<title>[^\n]{0,180})$"
)


class _HTMLTextExtractor(HTMLParser):
    _BLOCK_TAGS = {
        "br",
        "div",
        "h1",
        "h2",
        "h3",
        "li",
        "p",
        "section",
        "td",
        "th",
        "tr",
    }
    _IGNORED_TAGS = {"script", "style", "noscript"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._ignored_tags: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._ignored_tags:
            if tag in self._IGNORED_TAGS:
                self._ignored_tags.append(tag)
            return
        if tag in self._IGNORED_TAGS:
            self._ignored_tags.append(tag)
        elif tag in self._BLOCK_TAGS:
            self._parts.append("\n")
        elif tag == "img":
            alt_text = next(
                (value for name, value in attrs if name.lower() == "alt" and value),
                None,
            )
            if alt_text:
                self._parts.append(alt_text)

    def handle_endtag(self, tag: str) -> None:
        if self._ignored_tags:
            if tag == self._ignored_tags[-1]:
                self._ignored_tags.pop()
            return
        if tag in self._BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._ignored_tags:
            self._parts.append(data)

    def text(self) -> str:
        lines = (
            re.sub(r"\s+", " ", line).strip()
            for line in "".join(self._parts).splitlines()
        )
        return "\n".join(line for line in lines if line)


class _Response(Protocol):
    text: str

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
        sections = self._extract_sections(self._get_text(filing_url))
        if not sections:
            raise ValueError("Could not extract Item sections from the SEC filing")

        return FilingRecord(
            cik=normalized_cik,
            company_name=company_name,
            filing_date=filing_date,
            accession_number=accession_number,
            filing_url=filing_url,
            sections=sections,
        )

    def _get_text(self, url: str) -> str:
        response = self._session.get(
            url,
            headers={"User-Agent": self._user_agent},
            timeout=self._timeout,
        )
        response.raise_for_status()
        return response.text

    @staticmethod
    def _extract_sections(document: str) -> list[FilingSection]:
        parser = _HTMLTextExtractor()
        parser.feed(document)
        parser.close()
        text = parser.text()

        latest_heading: dict[str, re.Match[str]] = {}
        for match in _ITEM_HEADING.finditer(text):
            section_id = match.group("section").upper()
            if section_id in _SECTION_TITLES:
                latest_heading[section_id] = match

        headings = sorted(latest_heading.values(), key=lambda match: match.start())
        sections: list[FilingSection] = []
        for index, heading in enumerate(headings):
            end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
            section_text = text[heading.end() : end].strip()
            if not section_text:
                continue

            title = re.sub(r"[.\s]{2,}\d+\s*$", "", heading.group("title")).strip(
                " .-"
            )
            section_id = heading.group("section").upper()
            sections.append(
                FilingSection(
                    section_id=section_id,
                    title=title or _SECTION_TITLES[section_id],
                    text=section_text,
                )
            )
        return sections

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
