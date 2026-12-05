from __future__ import annotations

import json
from pathlib import Path
import re

from ..schemas.filing import FilingRecord

_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.-]{0,9}$")
_CIK_RE = re.compile(r"^\d{1,10}$")
_ACCESSION_RE = re.compile(r"^\d{10}-\d{2}-\d{6}$")
_PROJECT_ROOT = Path(__file__).resolve().parents[3]


def resolve_project_local_path(path: Path) -> Path:
    candidate = path if path.is_absolute() else _PROJECT_ROOT / path
    resolved = candidate.resolve()
    if not resolved.is_relative_to(_PROJECT_ROOT):
        raise ValueError(
            f"Configured data path must be inside the repository: {resolved}"
        )
    return resolved


class FilingCache:
    def __init__(self, data_dir: Path) -> None:
        self._data_dir = resolve_project_local_path(data_dir)

    def store_latest_pair(
        self,
        ticker: str,
        prior: FilingRecord,
        current: FilingRecord,
    ) -> None:
        normalized_ticker = normalize_ticker(ticker)
        if prior.cik != current.cik:
            raise ValueError("Both cached filings must belong to the same CIK")
        if prior.filing_date >= current.filing_date:
            raise ValueError("The prior filing date must be earlier than the current date")
        if prior.accession_number == current.accession_number:
            raise ValueError("Cannot cache a filing pair with duplicate accessions")

        filing_pair = (prior, current)
        filing_paths = tuple(
            self._filing_path(filing.cik, filing.accession_number)
            for filing in filing_pair
        )
        for filing, filing_path in zip(filing_pair, filing_paths, strict=True):
            self._write_atomic(filing_path, filing.model_dump_json(indent=2))

        index_path = resolve_project_local_path(
            self._data_dir / "cache" / "by_ticker" / f"{normalized_ticker}.json"
        )
        index = {
            "ticker": normalized_ticker,
            "cik": current.cik,
            "prior_accession_number": prior.accession_number,
            "current_accession_number": current.accession_number,
        }
        self._write_atomic(
            index_path,
            json.dumps(index, indent=2, ensure_ascii=False) + "\n",
        )

    def load_latest_pair(self, ticker: str) -> tuple[FilingRecord, FilingRecord]:
        normalized_ticker = normalize_ticker(ticker)
        index_path = resolve_project_local_path(
            self._data_dir / "cache" / "by_ticker" / f"{normalized_ticker}.json"
        )
        try:
            index = json.loads(index_path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise LookupError(
                f"No cached 10-K pair for {normalized_ticker}; "
                f"run `redline diff {normalized_ticker}` with network access first."
            ) from exc
        except json.JSONDecodeError as exc:
            raise ValueError(f"Cached filing index is invalid: {index_path}") from exc

        if not isinstance(index, dict) or index.get("ticker") != normalized_ticker:
            raise ValueError(f"Cached filing index is invalid: {index_path}")
        cik, prior_accession = _validate_path_components(
            index.get("cik"),
            index.get("prior_accession_number"),
        )
        current_cik, current_accession = _validate_path_components(
            index.get("cik"),
            index.get("current_accession_number"),
        )
        if current_cik != cik:
            raise ValueError("Cached filing index points to inconsistent CIK values")

        prior = self._read_filing(cik, prior_accession)
        current = self._read_filing(cik, current_accession)
        if prior.cik != current.cik or prior.cik != cik:
            raise ValueError("Cached filing index points to inconsistent CIK values")
        if (
            prior.accession_number != prior_accession
            or current.accession_number != current_accession
        ):
            raise ValueError("Cached filing index points to inconsistent accessions")
        return prior, current

    def _filing_path(self, cik: str, accession_number: str) -> Path:
        cik, accession_number = _validate_path_components(cik, accession_number)
        return resolve_project_local_path(
            self._data_dir
            / "cache"
            / cik
            / accession_number
            / "filing.json"
        )

    def _read_filing(self, cik: str, accession_number: str) -> FilingRecord:
        filing_path = self._filing_path(cik, accession_number)
        try:
            payload = filing_path.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise LookupError(
                f"Cached filing is missing: {filing_path}. "
                "Fetch the filing again without `--raw`."
            ) from exc
        return FilingRecord.model_validate_json(payload)

    @staticmethod
    def _write_atomic(path: Path, contents: str) -> None:
        safe_path = resolve_project_local_path(path)
        safe_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = safe_path.with_name(f".{safe_path.name}.tmp")
        temporary_path.write_text(contents, encoding="utf-8")
        temporary_path.replace(safe_path)


def normalize_ticker(ticker: str) -> str:
    normalized = ticker.strip().upper()
    if not _TICKER_RE.fullmatch(normalized):
        raise ValueError("Ticker must be 1-10 letters, digits, dots, or hyphens")
    return normalized


def _validate_path_components(
    cik: object,
    accession_number: object,
) -> tuple[str, str]:
    if not isinstance(cik, str) or not _CIK_RE.fullmatch(cik):
        raise ValueError("Cached filing index has an invalid CIK")
    if (
        not isinstance(accession_number, str)
        or not _ACCESSION_RE.fullmatch(accession_number)
    ):
        raise ValueError("Cached filing index has an invalid accession number")
    return cik, accession_number
