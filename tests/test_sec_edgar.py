from __future__ import annotations

from collections.abc import Mapping

import pytest

from redline.data.sec_edgar import SecEdgarClient


class FakeResponse:
    def __init__(self, *, payload: object = None, text: str = "") -> None:
        self.payload = payload
        self.text = text

    def raise_for_status(self) -> None:
        return None

    def json(self) -> object:
        return self.payload


class FakeSession:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = iter(responses)
        self.calls: list[tuple[str, Mapping[str, str], float]] = []

    def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str],
        timeout: float,
    ) -> FakeResponse:
        self.calls.append((url, headers, timeout))
        return next(self.responses)


def test_latest_10k_fetches_and_extracts_item_sections() -> None:
    html = """
    <html>
      <script>Item 1. Fake heading</script>
      <div>Table of Contents</div>
      <table><tr><td>Item 1. Business .... 1</td></tr></table>
      <div>Item 1. Business</div><p>Actual business section.</p>
      <div>Item 1A. Risk Factors</div><p>Actual risk section.</p>
      <div>Item 7. Management's Discussion</div><p>Actual discussion.</p>
    </html>
    """
    session = FakeSession(
        [
            FakeResponse(
                payload={
                    "name": "Example Corp",
                    "filings": {
                        "recent": {
                            "form": ["10-K", "10-Q"],
                            "accessionNumber": [
                                "0000123456-26-000001",
                                "0000123456-26-000002",
                            ],
                            "filingDate": ["2026-03-01", "2026-05-01"],
                            "primaryDocument": ["annual.htm", "quarterly.htm"],
                        }
                    },
                }
            ),
            FakeResponse(text=html),
        ]
    )

    filing = SecEdgarClient(
        "Example (contact: test@example.com)",
        session=session,
    ).latest_10k("123456")

    assert filing.cik == "0000123456"
    assert str(filing.filing_url).endswith("/annual.htm")
    assert [section.section_id for section in filing.sections] == ["1", "1A", "7"]
    assert filing.sections[0].text == "Actual business section."
    assert filing.sections[1].text == "Actual risk section."
    assert len(session.calls) == 2
    assert all(
        call[1]["User-Agent"] == "Example (contact: test@example.com)"
        for call in session.calls
    )


@pytest.mark.parametrize("cik", ["", "0", "abc", "12345678901"])
def test_invalid_cik_is_rejected_before_network_access(cik: str) -> None:
    session = FakeSession([])
    client = SecEdgarClient("Example (contact: test@example.com)", session=session)

    with pytest.raises(ValueError, match="CIK"):
        client.latest_10k(cik)

    assert session.calls == []


def test_missing_10k_is_reported() -> None:
    session = FakeSession(
        [
            FakeResponse(
                payload={
                    "name": "Example Corp",
                    "filings": {"recent": {"form": ["10-Q"]}},
                }
            )
        ]
    )

    with pytest.raises(LookupError, match="No recent 10-K"):
        SecEdgarClient(
            "Example (contact: test@example.com)",
            session=session,
        ).latest_10k("123456")


def test_unparseable_filing_sections_are_reported() -> None:
    session = FakeSession(
        [
            FakeResponse(
                payload={
                    "name": "Example Corp",
                    "filings": {
                        "recent": {
                            "form": ["10-K"],
                            "accessionNumber": ["0000123456-26-000001"],
                            "filingDate": ["2026-03-01"],
                            "primaryDocument": ["annual.htm"],
                        }
                    },
                }
            ),
            FakeResponse(text="<html><p>No Item headings.</p></html>"),
        ]
    )

    with pytest.raises(ValueError, match="Could not extract Item sections"):
        SecEdgarClient(
            "Example (contact: test@example.com)",
            session=session,
        ).latest_10k("123456")
