"""Writes a research run as a Markdown memo plus the full JSON audit trail."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from ..schemas.memo import MEMO_SECTIONS
from .research import ResearchResult

DISCLAIMER = (
    "Redline produces impersonal, educational research from public SEC filings. "
    "It is not investment advice and never recommends buying or selling a security."
)


def render_markdown(result: ResearchResult) -> str:
    memo, audit, snap = result.memo, result.audit, result.snapshot
    status = "PASS" if audit.passed else "NOT PASSED"
    lines = [
        f"# Redline Research Memo: {result.company_name} ({result.ticker})",
        "",
        f"*Run {result.run_id} · {result.created_at} · Audit: **{status}** after "
        f"{len(result.attempts)} attempt(s)*",
        "",
        f"> {DISCLAIMER}",
        "",
        "## Executive Summary",
        "",
        memo.executive_summary,
        "",
    ]
    for key, title in MEMO_SECTIONS:
        text = getattr(memo, key)
        if text:
            lines += [f"## {title}", "", text, ""]

    lines += ["## Verified Metrics", "", "| Metric | Value |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in snap.display.items() if v != "n/a"]

    if result.risk_changes:
        lines += ["", "## Risk Factor Changes vs. Prior 10-K", ""]
        for e in result.risk_changes:
            lines.append(f"- **{e.direction}** ({e.category}) {e.headline}: {e.what_changed}")

    if memo.findings:
        lines += ["", "## Filing Findings", ""]
        for f in memo.findings:
            lines.append(f"- **[{f.severity}] {f.title}** ({f.source_section}): {f.description}")

    if audit.issues:
        lines += ["", "## Open Audit Issues", ""]
        lines += [f"- **{i.severity}** {i.issue}" for i in audit.issues]

    lines += ["", "## Sources", ""]
    lines += [f"- {s}" for s in snap.sources]
    lines += [
        f"- Current 10-K: {result.current_filing['url']}",
        f"- Prior 10-K: {result.prior_filing['url']}",
    ]
    return "\n".join(lines) + "\n"


def export_result(result: ResearchResult, export_dir: Path) -> tuple[Path, Path]:
    export_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    md_path = export_dir / f"{result.ticker}-{stamp}.md"
    json_path = export_dir / f"{result.ticker}-{stamp}.audit.json"
    md_path.write_text(render_markdown(result), encoding="utf-8")
    json_path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    return md_path, json_path
