"""Interactive research desk (Phase 1 UI), built with rich.

Start it with `redline` (no arguments). All the work happens in
core/research.py; this file only reads commands and draws tables.
"""

from __future__ import annotations

import os
import shlex
import traceback

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table

from ..config import DEFAULT_AGENT_MODELS, Settings
from ..core.export import DISCLAIMER, export_result
from ..core.research import ResearchPipeline, ResearchResult
from ..data.calculators import format_metric
from ..schemas.filing import ChangeExplanation, DiffAuditReport, RiskDiff
from ..schemas.memo import MEMO_SECTIONS
from ..schemas.quant import QuantSnapshot

console = Console()

HELP = """[bold]Commands[/bold]
  [cyan]analyze <TICKER> [PEER ...][/cyan]  Full audited 5-stage research memo
  [cyan]diff <TICKER>[/cyan]                Redline Items 1A and 7 vs last year's 10-K, explained by Gemini
  [cyan]peers <TICKER> [PEER ...][/cyan]    Margins, ROIC, leverage and multiples vs peers
  [cyan]insider <TICKER>[/cyan]             Form 4 insider trades and recent 8-K filings
  [cyan]compare <T1> <T2>[/cyan]            Side-by-side verified metrics
  [cyan]ask <question>[/cyan]               Follow-up answered only from the last analysis
  [cyan]audit[/cyan]                        Every audit attempt and its issues
  [cyan]export[/cyan]                       Save the memo (Markdown) and audit trail (JSON)
  [cyan]history[/cyan]                      Past runs saved in the SQLite database
  [cyan]check[/cyan]                        Test your .env, Gemini, SEC, Yahoo and database
  [cyan]help[/cyan] / [cyan]quit[/cyan]"""

KEY_METRICS = [
    ("Revenue (latest FY)", "revenue_latest"), ("Revenue CAGR", "revenue_cagr"),
    ("Gross margin", "gross_margin"), ("Operating margin", "operating_margin"),
    ("Net margin", "net_margin"), ("FCF margin", "fcf_margin"),
    ("FCF / net income", "fcf_conversion"), ("SBC % revenue", "sbc_pct_revenue"),
    ("Debt / equity", "debt_to_equity"), ("Net debt / EBITDA", "net_debt_to_ebitda"),
    ("Interest coverage", "interest_coverage"), ("Current ratio", "current_ratio"),
    ("ROIC", "roic"), ("ROE", "roe"), ("Trailing P/E", "trailing_pe"),
    ("EV / EBITDA", "ev_to_ebitda"), ("Beta", "beta"), ("1y volatility", "volatility_1y"),
    ("Max drawdown (1y)", "max_drawdown"),
]


# ---------------------------------------------------------------------------
# Rendering helpers
# ---------------------------------------------------------------------------

def metrics_table(snapshots: list[QuantSnapshot]) -> Table:
    table = Table(title="Verified metrics (computed in Python from SEC XBRL)")
    table.add_column("Metric")
    for s in snapshots:
        table.add_column(s.ticker, justify="right")
    for label, key in KEY_METRICS:
        table.add_row(label, *[s.display.get(key, "n/a") for s in snapshots])
    return table


def flags_table(snapshot: QuantSnapshot) -> Table | None:
    if not snapshot.flags:
        return None
    table = Table(title=f"Rule-based anomaly flags: {snapshot.ticker}")
    for col in ("Severity", "Metric", "Why it matters"):
        table.add_column(col)
    colors = {"high": "red", "medium": "yellow", "low": "white"}
    for f in snapshot.flags:
        table.add_row(f"[{colors[f.severity]}]{f.severity}[/]", f.metric, f.message)
    return table


def peers_table(snapshot: QuantSnapshot) -> Table:
    table = Table(title=f"{snapshot.ticker} vs peers")
    for col in ("Metric", snapshot.ticker, "Peer median", "Percentile", "Peers"):
        table.add_column(col, justify="left" if col == "Metric" else "right")
    for p in snapshot.peers:
        table.add_row(
            p.metric,
            format_metric(p.metric, p.company_value),
            format_metric(p.metric, p.peer_median),
            "n/a" if p.percentile is None else f"{p.percentile:.0f}",
            ", ".join(p.peers_used),
        )
    return table


def changes_table(explanations: list[ChangeExplanation], report: DiffAuditReport | None) -> Table:
    failed = {i.change_id for i in report.issues} if report else set()
    table = Table(title="10-K redline: what changed and why it matters", show_lines=True)
    for col in ("Direction", "Change", "Quote", "Verified"):
        table.add_column(col)
    colors = {"new": "green", "escalated": "red", "softened": "cyan", "removed": "yellow", "reworded": "white"}
    for e in explanations:
        quote = e.current_quote or e.prior_quote
        table.add_row(
            f"[{colors.get(e.direction, 'white')}]{e.direction}[/]",
            f"[bold]{e.headline}[/bold]\n{e.what_changed}\n[dim]{e.why_it_matters}[/dim]",
            f"[dim]\"{quote[:300]}\"[/dim]",
            "[red]no[/red]" if e.change_id in failed else "[green]yes[/green]",
        )
    return table


def diff_summary(risk_diff: RiskDiff) -> None:
    for s in risk_diff.sections:
        counts = {k: sum(c.change_type == k for c in s.changes) for k in ("added", "removed", "modified", "moved")}
        console.print(
            f"Item {s.section_id} {s.title}: [green]+{counts['added']} added[/green], "
            f"[yellow]-{counts['removed']} removed[/yellow], ~{counts['modified']} modified, "
            f"{counts['moved']} moved, {s.unchanged_count} unchanged"
        )


def show_result(result: ResearchResult) -> None:
    status = "[bold green]AUDIT PASSED[/]" if result.passed else "[bold red]AUDIT NOT PASSED[/]"
    console.print(Panel(
        f"[bold]{result.company_name} ({result.ticker})[/bold]   {status}   "
        f"attempts: {len(result.attempts)}\n"
        f"10-K filed {result.current_filing['filing_date']} vs {result.prior_filing['filing_date']}"
    ))
    console.print(f"[dim]{DISCLAIMER}[/dim]")
    console.print(metrics_table([result.snapshot]))
    if (ft := flags_table(result.snapshot)) is not None:
        console.print(ft)
    console.print(Panel(Markdown(result.memo.executive_summary), title="Executive Summary", title_align="left"))
    for key, title in MEMO_SECTIONS:
        text = getattr(result.memo, key)
        if text:
            console.print(Panel(Markdown(text), title=title, title_align="left"))
    if not result.passed:
        console.print("[yellow]Type `audit` to see what the auditor could not verify.[/yellow]")


def show_audit(result: ResearchResult) -> None:
    for attempt in result.attempts:
        tag = "[green]PASS[/green]" if attempt.passed else "[red]FAIL[/red]"
        console.print(f"\n[bold]Attempt {attempt.attempt_number}[/bold] {tag}: {attempt.summary}")
        for issue in attempt.issues:
            console.print(f"  [{'red' if issue['severity'] in ('high', 'critical') else 'yellow'}]"
                          f"{issue['severity']}[/] {issue['issue']}")
    if result.findings:
        table = Table(title="Filing evidence used", show_lines=True)
        for col in ("Finding", "Evidence", "Section"):
            table.add_column(col)
        for f in result.findings:
            table.add_row(f.title, f"[dim]{f.evidence[:300]}[/dim]", f.source_section)
        console.print(table)


# ---------------------------------------------------------------------------
# `check`: proves every outside connection works
# ---------------------------------------------------------------------------

def run_check(settings: Settings) -> bool:
    table = Table(title="Redline setup check")
    for col in ("Check", "Result", "Details"):
        table.add_column(col)
    ok_all = True

    def row(name: str, ok: bool, detail: str) -> None:
        nonlocal ok_all
        ok_all = ok_all and ok
        table.add_row(name, "[green]OK[/green]" if ok else "[red]FAIL[/red]", detail)

    key = settings.gemini_api_key
    row("GEMINI_API_KEY in .env", bool(key), "set" if key else "empty: add your free AI Studio key")
    email = settings.sec_identity_email or ""
    email_ok = "@" in email and "your-email" not in email and "example.com" not in email
    row("SEC_IDENTITY_EMAIL in .env", email_ok, email if email_ok else "missing or still the placeholder")
    row("Database path (REDLINE_DB_PATH)", True, str(settings.db_path))

    try:
        from ..storage.audit_store import AuditStore

        AuditStore(settings.db_path).list_runs(1)
        row("SQLite database", True, f"ready at {settings.db_path.resolve()}")
    except Exception as exc:
        row("SQLite database", False, str(exc))

    if key:
        from ..agents.base import GeminiAgent

        for model in sorted({settings.model_for(a) for a in DEFAULT_AGENT_MODELS}):
            agent = GeminiAgent(settings)
            agent._model = model
            agent._fallback_model = None
            agent._max_retries = 0
            try:
                reply = agent._generate_text("Reply with the single word OK.")
                row(f"Gemini model {model}", True, f"replied: {reply[:40]!r}")
            except Exception as exc:
                row(f"Gemini model {model}", False, str(exc)[:160])

    if email_ok:
        try:
            from edgar import Company, set_identity

            set_identity(f"Redline {email}")
            company = Company("AAPL")
            row("SEC EDGAR (edgartools)", True, f"found {company.name}")
        except Exception as exc:
            row("SEC EDGAR (edgartools)", False, str(exc)[:160])

    try:
        from ..data.market_yf import YahooFinanceClient

        bars = YahooFinanceClient().history("AAPL", period="5d")
        row("Yahoo Finance (yfinance)", True, f"{len(bars)} recent AAPL prices")
    except Exception as exc:
        row("Yahoo Finance (yfinance)", False, str(exc)[:160])

    console.print(table)
    return ok_all


# ---------------------------------------------------------------------------
# The command loop
# ---------------------------------------------------------------------------

class ResearchDesk:
    def __init__(self, settings: Settings, pipeline: ResearchPipeline | None = None) -> None:
        self.settings = settings
        self._pipeline = pipeline
        self.last: ResearchResult | None = None

    @property
    def pipeline(self) -> ResearchPipeline:
        if self._pipeline is None:
            self._pipeline = ResearchPipeline.from_settings(self.settings)
        return self._pipeline

    def _status(self, label: str):
        return console.status(f"[cyan]{label}")

    def handle(self, line: str) -> bool:
        """Run one command. Returns False when the user wants to quit."""
        try:
            parts = shlex.split(line)
        except ValueError as exc:
            console.print(f"[red]{exc}[/red]")
            return True
        if not parts:
            return True
        cmd, args = parts[0].lower(), [a.upper() for a in parts[1:]]

        if cmd in ("quit", "exit", "q"):
            return False
        if cmd == "help":
            console.print(HELP)
        elif cmd == "check":
            run_check(self.settings)
        elif cmd == "analyze" and args:
            with self._status("Analyzing") as status:
                result = self.pipeline.research(
                    args[0], peers=args[1:] or None, progress=lambda m: status.update(f"[cyan]{m}")
                )
            self.last = result
            show_result(result)
        elif cmd == "diff" and args:
            with self._status("Diffing") as status:
                risk_diff, explanations, report = self.pipeline.diff(
                    args[0], progress=lambda m: status.update(f"[cyan]{m}")
                )
            diff_summary(risk_diff)
            console.print(changes_table(explanations, report))
        elif cmd == "peers" and args:
            with self._status("Benchmarking") as status:
                snap = self.pipeline.build_snapshot(
                    args[0], peers=args[1:] or None, progress=lambda m: status.update(f"[cyan]{m}")
                )
            if not snap.peers:
                console.print("[yellow]No peer data. Name peers yourself, e.g. `peers NVDA AMD INTC AVGO`.[/yellow]")
            else:
                console.print(peers_table(snap))
        elif cmd == "insider" and args:
            with self._status("Reading Form 4 and 8-K filings"):
                summary, events = self.pipeline.insider(args[0])
            table = Table(title=f"Open-market insider trades, last {summary.window_days} days "
                                f"({summary.filings_reviewed} Form 4s read)")
            for col in ("", "Transactions", "Shares", "Value (USD)"):
                table.add_column(col, justify="right")
            table.add_row("Buys", str(summary.buy_transactions), f"{summary.shares_bought:,.0f}", f"${summary.value_bought:,.0f}")
            table.add_row("Sells", str(summary.sell_transactions), f"{summary.shares_sold:,.0f}", f"${summary.value_sold:,.0f}")
            console.print(table)
            for note in summary.notable:
                console.print(f"  • {note}")
            events_table = Table(title="Recent 8-K filings")
            for col in ("Filed", "Item codes", "Accession"):
                events_table.add_column(col)
            for e in events:
                events_table.add_row(e.filing_date, e.items or "-", e.accession_number)
            console.print(events_table)
        elif cmd == "compare" and len(args) >= 2:
            with self._status("Comparing") as status:
                snaps = self.pipeline.compare(args[0], args[1], progress=lambda m: status.update(f"[cyan]{m}"))
            console.print(metrics_table(snaps))
        elif cmd == "ask" and len(parts) > 1:
            if self.last is None:
                console.print("Run `analyze <TICKER>` first.")
            else:
                with self._status("Thinking"):
                    answer = self.pipeline.ask(self.last, " ".join(parts[1:]))
                sources = ", ".join(answer.sources) or "session evidence"
                console.print(Panel(Markdown(answer.answer), title="Answer", subtitle=f"sources: {sources}"))
        elif cmd == "audit":
            if self.last is None:
                console.print("Run `analyze <TICKER>` first.")
            else:
                show_audit(self.last)
        elif cmd == "export":
            if self.last is None:
                console.print("Run `analyze <TICKER>` first.")
            else:
                md, js = export_result(self.last, self.settings.export_dir)
                console.print(f"Saved memo to [bold]{md}[/bold] and audit trail to [bold]{js}[/bold]")
        elif cmd == "history":
            from ..storage.audit_store import AuditStore

            table = Table(title=f"Saved runs ({self.settings.db_path})")
            for col in ("When (UTC)", "Ticker", "Audit", "Run ID"):
                table.add_column(col)
            for run_id, ticker, created, passed in AuditStore(self.settings.db_path).list_runs():
                table.add_row(created[:19], ticker, "PASS" if passed else "not passed", run_id)
            console.print(table)
        else:
            console.print("Unknown command or missing argument. Type [cyan]help[/cyan].")
        return True

    def loop(self) -> None:
        console.print(Panel(f"[bold red]Redline[/bold red] research desk\n{DISCLAIMER}",
                            subtitle="type help for commands, check to test your setup"))
        while True:
            try:
                line = console.input("[bold red]redline>[/bold red] ")
            except (EOFError, KeyboardInterrupt):
                break
            try:
                if not self.handle(line):
                    break
            except KeyboardInterrupt:
                console.print("[yellow]Cancelled.[/yellow]")
            except Exception as exc:  # keep the desk open after any error
                console.print(f"[red]Error:[/red] {exc}")
                if os.getenv("REDLINE_DEBUG"):
                    console.print(traceback.format_exc())


def run_desk(settings: Settings | None = None) -> int:
    ResearchDesk(settings or Settings.from_env()).loop()
    return 0
