from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from ..config import Settings
from ..core.session import AnalysisSession
from ..core.orchestrator import RedlineOrchestrator
from ..data.sec_edgar import SecEdgarClient


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="redline",
        description="Analyze an SEC 10-K filing and audit the resulting memo.",
    )
    parser.add_argument("cik", help="SEC Central Index Key (CIK)")
    parser.add_argument(
        "--max-audit-attempts",
        type=int,
        default=3,
        help="Maximum audit/revision rounds (default: 3)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional path for the full JSON memo and audit result",
    )
    return parser


def _result_payload(session: AnalysisSession) -> dict[str, object]:
    return {
        "run_id": session.run_id,
        "passed": session.passed,
        "attempt_count": len(session.attempts),
        "memo": session.memo.model_dump(mode="json"),
        "audit_result": session.audit_result.model_dump(mode="json"),
    }


def _print_summary(session: AnalysisSession) -> None:
    status = "PASSED" if session.passed else "FAILED"
    print(f"Company: {session.memo.company_name}")
    print(f"Filing: {session.memo.filing_accession_number}")
    print(f"Audit: {status} ({len(session.attempts)} attempt(s))")
    print(f"\n{session.memo.executive_summary}")

    if session.memo.findings:
        print("\nFindings:")
        for finding in session.memo.findings:
            print(f"- [{finding.severity}] {finding.title}: {finding.description}")

    if session.audit_result.issues:
        print("\nAudit issues:")
        for issue in session.audit_result.issues:
            print(f"- [{issue.severity}] {issue.issue}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.max_audit_attempts < 1:
        parser.error("--max-audit-attempts must be at least one")

    settings = Settings.from_env()
    if not settings.sec_user_agent:
        parser.error("SEC_USER_AGENT must include your application name and contact")
    if not settings.gemini_api_key:
        parser.error("GEMINI_API_KEY must be configured")
    if not settings.gemini_model:
        parser.error("GEMINI_MODEL must be configured")

    filing = SecEdgarClient(settings.sec_user_agent).latest_10k(args.cik)
    session = RedlineOrchestrator(
        settings,
        max_audit_attempts=args.max_audit_attempts,
    ).analyze(filing)
    _print_summary(session)

    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(_result_payload(session), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(f"\nJSON result written to {args.output}")

    return 0 if session.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
