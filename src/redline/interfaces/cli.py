from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
import re
import sys

from ..config import Settings
from ..core.session import AnalysisSession
from ..core.orchestrator import RedlineOrchestrator
from ..data.edgar_provider import EdgarToolsFilingProvider
from ..data.filing_cache import FilingCache, normalize_ticker
from ..data.sec_edgar import SecEdgarClient
from ..data.text_diff import (
    DEFAULT_DIFF_SECTIONS,
    SUPPORTED_DIFF_SECTIONS,
    diff_filings,
)
from ..schemas.filing import RiskDiff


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


def _build_main_help_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="redline",
        usage="redline [COMMAND] [ARGS]",
        description=(
            "Run `redline` with no arguments to start the interactive research desk. "
            "This help page does not make network or API requests."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
One-shot commands:
  redline analyze TICKER [PEER ...] [--export]
      Run the full audited research workflow.
  redline diff TICKER [--section ITEM] [--raw] [--top N]
      Compare two 10-K filings; --raw reads the local cache only.
  redline peers TICKER [PEER ...]
      Calculate and compare peer metrics.
  redline insider TICKER
      Review recent Form 4 trades and 8-K filings.
  redline compare TICKER TICKER
      Compare verified financial metrics.
  redline check
      Test Gemini, SEC, Yahoo Finance, and SQLite connectivity.
  redline history
      List saved research runs.
  redline CIK [--max-audit-attempts N] [--output FILE]
      Run the legacy filing-only workflow for an SEC CIK.

Interactive-only commands (start with `redline`, then type `help`):
  ask QUESTION   audit   export   history   help   quit

Examples:
  redline diff NVDA
  redline diff AAPL --section 1A --section 7A
  redline analyze NVDA AMD INTC --export
""",
    )
    return parser


def _show_main_help() -> int:
    _build_main_help_parser().print_help()
    return 0


def _build_diff_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="redline diff",
        description="Compare two SEC 10-K filings deterministically.",
    )
    parser.add_argument("ticker", help="Company ticker symbol")
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Read cached filings only; do not make SEC or Gemini requests",
    )
    parser.add_argument(
        "--section",
        action="append",
        choices=(*SUPPORTED_DIFF_SECTIONS, "all"),
        help="Section to compare; repeat to select multiple sections (default: 1A and 7)",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=10,
        help="Maximum ranked changes to show per section (default: 10)",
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


def _selected_diff_sections(
    requested: Sequence[str] | None,
    parser: argparse.ArgumentParser,
) -> tuple[str, ...]:
    if not requested:
        return DEFAULT_DIFF_SECTIONS
    if "all" in requested:
        if len(requested) != 1:
            parser.error("'all' cannot be combined with individual sections")
        return SUPPORTED_DIFF_SECTIONS
    return tuple(requested)


def _print_diff(result: RiskDiff, *, top: int, raw: bool) -> None:
    print(
        f"Company: {result.company_name} (CIK {result.cik})\n"
        f"10-K comparison: {result.prior_filing_date} "
        f"({result.prior_accession_number}) to {result.current_filing_date} "
        f"({result.current_accession_number})"
    )
    print(f"Prior filing: {result.prior_filing_url}")
    print(f"Current filing: {result.current_filing_url}")
    print(
        "Mode: cached deterministic diff"
        if raw
        else "Mode: SEC-fetched deterministic diff (Gemini explains the top changes when GEMINI_API_KEY is set)"
    )

    for section in result.sections:
        counts = {
            change_type: sum(
                change.change_type == change_type for change in section.changes
            )
            for change_type in ("added", "removed", "modified", "moved")
        }
        print(
            f"\nItem {section.section_id} - {section.title}: "
            f"+{counts['added']} added, -{counts['removed']} removed, "
            f"~{counts['modified']} modified, {counts['moved']} moved, "
            f"{section.unchanged_count} unchanged"
        )
        if section.warning:
            print(f"Warning: {section.warning}")
        if section.prior_confidence is not None or section.current_confidence is not None:
            print(
                "Section confidence: "
                f"prior={section.prior_confidence}, "
                f"current={section.current_confidence}"
            )
        for warning in section.warnings:
            print(f"Warning: {warning}")

        for index, change in enumerate(section.changes[:top], start=1):
            source_text = change.current_text or change.prior_text
            headline = (
                change.current_heading
                or change.prior_heading
                or re.sub(r"\s+", " ", source_text).strip()
            )
            print(
                f"{index:>2}. {change.change_type.upper():<8} "
                f"{change.materiality_score:>3}/100  {headline[:120]}"
            )
            if raw:
                if change.prior_text:
                    print(f"    prior:   {change.prior_text}")
                if change.current_text:
                    print(f"    current: {change.current_text}")


def _run_diff(argv: Sequence[str]) -> int:
    parser = _build_diff_parser()
    args = parser.parse_args(argv)
    if args.top < 1:
        parser.error("--top must be at least one")
    sections = _selected_diff_sections(args.section, parser)
    try:
        ticker = normalize_ticker(args.ticker)
    except ValueError as exc:
        parser.error(str(exc))
    settings = Settings.from_env()
    try:
        cache = FilingCache(settings.data_dir)
    except ValueError as exc:
        parser.error(str(exc))

    if args.raw:
        try:
            prior, current = cache.load_latest_pair(ticker)
        except (LookupError, ValueError) as exc:
            parser.error(str(exc))
    else:
        identity_email = settings.sec_identity_email
        if (
            not identity_email
            or "your-email" in identity_email.lower()
        ):
            parser.error(
                "Set SEC_IDENTITY_EMAIL to your contact email before fetching SEC data"
            )
        try:
            provider = EdgarToolsFilingProvider(identity_email, settings.data_dir)
            prior, current = provider.latest_two_10ks(
                ticker,
                section_ids=SUPPORTED_DIFF_SECTIONS,
            )
            cache.store_latest_pair(ticker, prior, current)
        except LookupError as exc:
            parser.error(str(exc))
        except ValueError as exc:
            parser.error(str(exc))

    result = diff_filings(prior, current, section_ids=sections)
    _print_diff(result, top=args.top, raw=args.raw)

    if not args.raw and settings.gemini_api_key:
        from ..agents.diff_agent import DiffAgent

        print("\nGemini explanations (each checked by the diff verifier):")
        explanations, report = DiffAgent(settings).explain(result, per_section=args.top)
        failed = {issue.change_id for issue in report.issues}
        for explanation in explanations:
            mark = "UNVERIFIED" if explanation.change_id in failed else "verified"
            print(
                f"- [{explanation.direction}/{explanation.category}] {explanation.headline} "
                f"({mark})\n    {explanation.what_changed}\n    Why it matters: "
                f"{explanation.why_it_matters}"
            )
    return 0


def _run_analyze(argv: Sequence[str]) -> int:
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


_DESK_COMMANDS = {"analyze", "peers", "insider", "compare", "check", "history"}


def _run_desk_command(arguments: Sequence[str]) -> int:
    """One-shot version of an interactive-desk command, e.g. `redline analyze NVDA`."""
    from .desk import ResearchDesk, run_check

    settings = Settings.from_env()
    if arguments[0] == "check":
        return 0 if run_check(settings) else 1
    desk = ResearchDesk(settings)
    try:
        desk.handle(" ".join(a for a in arguments if not a.startswith("--")))
    except ValueError as exc:
        print(f"redline: {exc}", file=sys.stderr)
        return 2
    if desk.last is not None and "--export" in arguments:
        desk.handle("export")
    return 0 if desk.last is None or desk.last.passed else 1


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(argv) if argv is not None else sys.argv[1:]
    if arguments in (["--help"], ["-h"], ["help"]):
        return _show_main_help()
    if not arguments:
        from .desk import run_desk

        return run_desk()  # interactive research desk
    if arguments[0] == "diff":
        return _run_diff(arguments[1:])
    if arguments[0] in _DESK_COMMANDS:
        return _run_desk_command(arguments)
    if not arguments[0].strip().isdigit() and not arguments[0].startswith("-"):
        # A ticker such as NVDA runs the full research pipeline.
        return _run_desk_command(["analyze", *arguments])
    return _run_analyze(arguments)  # a CIK runs the original filing-only analysis


if __name__ == "__main__":
    raise SystemExit(main())
