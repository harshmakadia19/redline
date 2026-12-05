import sqlite3
from datetime import UTC

import pytest

from redline.agents.auditor_agent import AuditResult
from redline.schemas import AnalysisMemo
from redline.storage import AuditStore


def test_audit_store_round_trips_attempts_without_prompt_or_credentials(
    temp_dir,
) -> None:
    store = AuditStore(temp_dir / "audit.sqlite3")
    memo = AnalysisMemo(
        company_name="Example Corp",
        filing_accession_number="0000123456-26-000001",
        executive_summary="Review completed.",
    )
    audit = AuditResult(passed=True, summary="No material issues.")

    saved = store.save_attempt("  run-1  ", 1, memo, audit)
    restored = store.get_attempts("run-1")

    assert saved.run_id == "run-1"
    assert saved.created_at.tzinfo == UTC
    assert len(restored) == 1
    assert restored[0].memo == memo
    assert restored[0].audit_result == audit

    with sqlite3.connect(temp_dir / "audit.sqlite3") as connection:
        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(audit_attempts)")
        }
        assert {"memo_json", "audit_json"}.issubset(columns)
        assert not {"prompt", "api_key", "gemini_api_key"}.intersection(columns)


def test_audit_store_rejects_invalid_attempts(temp_dir) -> None:
    store = AuditStore(temp_dir / "audit.sqlite3")
    memo = AnalysisMemo(
        company_name="Example Corp",
        filing_accession_number="accession",
        executive_summary="Review.",
    )
    audit = AuditResult(passed=True, summary="Passed.")

    with pytest.raises(ValueError, match="run_id"):
        store.save_attempt(" ", 1, memo, audit)
    with pytest.raises(ValueError, match="attempt_number"):
        store.save_attempt("run-1", 0, memo, audit)


def test_audit_store_preserves_append_only_attempt_history(temp_dir) -> None:
    store = AuditStore(temp_dir / "audit.sqlite3")
    memo = AnalysisMemo(
        company_name="Example Corp",
        filing_accession_number="accession",
        executive_summary="Review.",
    )
    audit = AuditResult(passed=False, summary="Needs revision.")

    store.save_attempt("run-1", 1, memo, audit)
    with pytest.raises(sqlite3.IntegrityError):
        store.save_attempt("run-1", 1, memo, audit)

    assert len(store.get_attempts("run-1")) == 1
