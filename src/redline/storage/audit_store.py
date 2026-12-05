from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..agents.auditor_agent import AuditResult
from ..schemas.memo import AnalysisMemo


@dataclass(frozen=True, slots=True)
class AuditAttempt:
    run_id: str
    attempt_number: int
    created_at: datetime
    memo: AnalysisMemo
    audit_result: AuditResult


class AuditStore:
    def __init__(self, db_path: str | Path) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def save_attempt(
        self,
        run_id: str,
        attempt_number: int,
        memo: AnalysisMemo,
        audit_result: AuditResult,
    ) -> AuditAttempt:
        normalized_run_id = run_id.strip()
        if not normalized_run_id:
            raise ValueError("run_id must not be empty")
        if attempt_number < 1:
            raise ValueError("attempt_number must be at least one")

        created_at = datetime.now(UTC)
        with closing(sqlite3.connect(self._db_path)) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO audit_attempts (
                        run_id,
                        attempt_number,
                        created_at,
                        company_name,
                        filing_accession_number,
                        passed,
                        memo_json,
                        audit_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        normalized_run_id,
                        attempt_number,
                        created_at.isoformat(),
                        memo.company_name,
                        memo.filing_accession_number,
                        int(audit_result.passed),
                        memo.model_dump_json(),
                        audit_result.model_dump_json(),
                    ),
                )
        return AuditAttempt(
            run_id=normalized_run_id,
            attempt_number=attempt_number,
            created_at=created_at,
            memo=memo,
            audit_result=audit_result,
        )

    def get_attempts(self, run_id: str) -> list[AuditAttempt]:
        with closing(sqlite3.connect(self._db_path)) as connection:
            rows = connection.execute(
                """
                SELECT
                    run_id,
                    attempt_number,
                    created_at,
                    memo_json,
                    audit_json
                FROM audit_attempts
                WHERE run_id = ?
                ORDER BY attempt_number
                """,
                (run_id,),
            ).fetchall()

        return [
            AuditAttempt(
                run_id=row[0],
                attempt_number=row[1],
                created_at=datetime.fromisoformat(row[2]),
                memo=AnalysisMemo.model_validate_json(row[3]),
                audit_result=AuditResult.model_validate_json(row[4]),
            )
            for row in rows
        ]

    def _initialize(self) -> None:
        with closing(sqlite3.connect(self._db_path)) as connection:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS audit_attempts (
                        run_id TEXT NOT NULL,
                        attempt_number INTEGER NOT NULL CHECK (attempt_number > 0),
                        created_at TEXT NOT NULL,
                        company_name TEXT NOT NULL,
                        filing_accession_number TEXT NOT NULL,
                        passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
                        memo_json TEXT NOT NULL,
                        audit_json TEXT NOT NULL,
                        PRIMARY KEY (run_id, attempt_number)
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS research_runs (
                        run_id TEXT PRIMARY KEY,
                        ticker TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
                        result_json TEXT NOT NULL
                    )
                    """
                )

    # ------------------------------------------------------------------
    # Full research runs (one row per `analyze`), used by history/export.
    # ------------------------------------------------------------------
    def save_run(
        self, run_id: str, ticker: str, passed: bool, result_json: str
    ) -> None:
        with closing(sqlite3.connect(self._db_path)) as connection:
            with connection:
                connection.execute(
                    "INSERT OR REPLACE INTO research_runs "
                    "(run_id, ticker, created_at, passed, result_json) VALUES (?, ?, ?, ?, ?)",
                    (run_id, ticker, datetime.now(UTC).isoformat(), int(passed), result_json),
                )

    def list_runs(self, limit: int = 20) -> list[tuple[str, str, str, bool]]:
        """(run_id, ticker, created_at, passed), newest first."""
        with closing(sqlite3.connect(self._db_path)) as connection:
            rows = connection.execute(
                "SELECT run_id, ticker, created_at, passed FROM research_runs "
                "ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [(r[0], r[1], r[2], bool(r[3])) for r in rows]

    def load_run(self, run_id: str) -> str | None:
        with closing(sqlite3.connect(self._db_path)) as connection:
            row = connection.execute(
                "SELECT result_json FROM research_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
        return row[0] if row else None
