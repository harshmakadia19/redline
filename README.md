# Redline

Redline is an educational research desk for comparing public-company filings. It retrieves SEC data, calculates financial metrics in Python, and uses specialized Google Gemini agents to explain the evidence and draft a research memo. Deterministic checks independently verify key numbers, advice language, and quotes used to explain filing changes.

> Redline produces impersonal, educational research from public SEC filings. It is not investment, legal, or accounting advice, and it never recommends buying or selling a security.

## Requirements

- Python 3.11 or newer
- A free Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey). A Gemini app subscription (for example a student AI Plus/Pro plan) does not change API limits, and the API key has its own free tier.
- A real contact email for SEC EDGAR (the SEC requires one from every automated client)

## Install

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install -e ".[dev]"
```

## Configure (.env)

```bash
test -f .env || cp .env.example .env
```

In Windows PowerShell, use:

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

If `.env` already exists, edit it instead of copying over it. Add your Gemini API key to `GEMINI_API_KEY` and a real contact email to `SEC_IDENTITY_EMAIL`. Never paste the API key into source code or commit `.env`.

| Variable | Purpose | Default |
|---|---|---|
| `GEMINI_API_KEY` | Your Gemini API key (**required**) | none |
| `GEMINI_MODEL_AUDITOR` | Model for the Compliance Auditor | `gemini-4-hydrogen` |
| `GEMINI_MODEL_ANALYST` | Model for the Lead Analyst and `ask` | `gemini-3.8-flash` |
| `GEMINI_MODEL_FILING` | Model for the Filing and Diff agents | `gemini-3.8-flash` |
| `GEMINI_MODEL_QUANT` | Model for the Quant Agent | `gemini-3.5-flash-lite` |
| `GEMINI_MODEL_NEWS` | Model for the Google Search news brief | `gemini-3.5-flash-lite` |
| `GEMINI_FALLBACK_MODEL` | Used automatically on rate limits or an unavailable model | `gemini-3.5-flash-lite` |
| `GEMINI_MODEL` | Optional general model, used when an agent-specific model is blank | blank |
| `REDLINE_USE_SEARCH` | Google Search grounding for post-filing news | `true` |
| `SEC_IDENTITY_EMAIL` | Your contact email for SEC requests (**required**) | none |
| `SEC_USER_AGENT` | Optional; built from the email if blank | auto |
| `REDLINE_DB_PATH` | **SQLite database** for every run and audit attempt | `.redline/audit.sqlite3` |
| `REDLINE_DATA_DIR` | Cache for downloaded filings (inside the project) | `.redline/data` |
| `REDLINE_EXPORT_DIR` | Where `export` writes memos | `exports` |
| `REDLINE_MAX_AUDIT_ATTEMPTS` | First audit plus revisions | `3` |
| `REDLINE_HISTORY_YEARS` | Years of 10-K financials | `5` |

Agent-specific `GEMINI_MODEL_<AGENT>` values take precedence over `GEMINI_MODEL`. To use one model for all agents, clear the agent-specific values. The database file and tables are created automatically when you first run `analyze` or `check`.

The Gemini client retries rate-limited requests with delays of 5, 10, and 20 seconds, then can try `GEMINI_FALLBACK_MODEL`. Retries and fallbacks are additional API requests. Model access and quotas depend on your Google AI Studio account; check your limits at <https://aistudio.google.com/rate-limit>.

## First run: check your setup

```bash
redline check
```

This makes a small Gemini request for each distinct configured model, looks up AAPL on SEC EDGAR, fetches recent Yahoo prices, and opens the database. With the template's default model settings, that is up to three Gemini requests, plus the SEC and Yahoo checks. It is optional; skip it if you want to avoid test API calls and proceed directly to the command you intend to use.

## Use it

Start the interactive research desk:

```bash
redline
```

For the complete command summary without starting a workflow, run:

```bash
redline --help
```

The desk starts without making API requests. Type `help` at the `redline>` prompt to see commands, and `quit` to exit.

| Desk command | What it does | External requests |
|---|---|---|
| `analyze NVDA [AMD INTC]` | Full audited research memo; optional peer tickers | SEC, Yahoo Finance, Gemini; optional Google Search |
| `diff NVDA` | Compare Items 1A and 7 in the latest two 10-Ks and explain selected changes | SEC and Gemini |
| `diff NVDA --raw` | Show a cached deterministic diff without SEC or Gemini requests | None; requires a cached filing pair |
| `peers NVDA AMD INTC AVGO` | Compare calculated metrics and peer percentiles | SEC and Yahoo Finance |
| `insider NVDA` | Summarize recent Form 4 open-market trades and 8-K filings | SEC |
| `compare AMD NVDA` | Compare verified metrics for two companies | SEC and Yahoo Finance |
| `ask what changed in the risk factors?` | Answer from the most recent analysis in this desk session | Gemini |
| `audit` | Show each audit attempt and its issues | None |
| `export` | Write a Markdown memo and JSON audit trail under `exports/` | None |
| `history` | List research runs saved in SQLite | None |
| `check` | Test Gemini models, SEC, Yahoo Finance, and SQLite | Gemini, SEC, and Yahoo Finance |

Common one-shot commands:

```bash
redline analyze NVDA --export
redline peers NVDA AMD INTC
redline insider NVDA
redline compare AMD NVDA
redline diff AAPL --section 1A --section 7A
redline diff AAPL --section all --top 5
redline diff AAPL --raw
redline history
```

`--section` can be repeated to choose Items `1A`, `7`, `1C`, or `7A`. The default diff compares Items `1A` and `7`; `--raw` reads the local cache only. `ask`, `audit`, and `export` are available inside the interactive desk. Passing a numeric CIK, such as `redline 0000320193`, runs the earlier filing-only review rather than the full ticker research pipeline.

Set `REDLINE_DEBUG=1` to print full tracebacks.

## How it works

The full `analyze` command separates data retrieval and arithmetic from language-model interpretation:

```mermaid
flowchart TD
    SEC["SEC EDGAR<br/>10-Ks, XBRL, Form 4, 8-K"] --> DATA["Stage 0: fetch and normalize data"]
    YF["Yahoo Finance<br/>price history"] --> DATA
    DATA --> CALC["Python calculators<br/>metrics, peer comparisons, flags"]
    DATA --> DIFF["Deterministic 10-K text diff"]
    CALC --> QUANT["Quant Agent"]
    DATA --> FILING["Filing Agent"]
    DIFF --> DIFF_AGENT["Diff Agent"]
    DIFF_AGENT --> DVERIFY["Diff Verifier<br/>quotes, numbers, direction, advice"]
    QUANT --> ANALYST["Analyst Agent<br/>8-section memo"]
    FILING --> ANALYST
    DVERIFY --> ANALYST
    NEWS["Optional News Agent<br/>Google Search"] -. if enabled .-> ANALYST
    ANALYST --> REVIEW["Auditor Agent + NumberGuard"]
    REVIEW -->|"pass or attempt limit reached"| RESULT["ResearchResult"]
    REVIEW -->|"revise, within configured limit"| ANALYST
    RESULT --> STORE["SQLite research run<br/>and audit attempts"]
    RESULT -->|"on export command"| EXPORT["Markdown and JSON files"]
```

### Pipeline stages

| Stage | What happens | Main components |
|---|---|---|
| 0. Data | Fetch the two latest 10-Ks and relevant sections; load annual XBRL facts, market history, Form 4 activity, and recent 8-K filings. Normalize the inputs for the analysis. | `edgartools`, `XbrlFinancialsProvider`, `InsiderProvider`, `YahooFinanceClient` |
| 0. Calculations | Compute metrics in Python, compare peers, and flag unusual trends. Gemini does not calculate the reported metrics. | `data/calculators.py` |
| 1. Quant | Explain the already-computed metrics in plain language. | Quant Agent |
| 2. Filing and diff | Extract findings with filing evidence; separately compare risk disclosures and explain selected changes. | Filing Agent, `text_diff.py`, Diff Agent |
| 2. Diff verification | Reject explanations whose quotes are not grounded in the filing, whose numbers are unsupported by the quotes, whose direction conflicts with the diff, or that contain advisory language. | `diff_verifier.py` |
| 3. Memo | Draft the eight-section research memo from the structured context; optionally include post-filing news. | Analyst Agent, optional News Agent |
| 4. Audit and revision | Combine the Gemini auditor's review with deterministic number/advice checks. If issues remain, ask the analyst to revise until the audit passes or reaches the attempt limit. | Auditor Agent, `NumberGuard`, `AuditLoop` |

Structured Gemini responses are validated against Pydantic schemas before the next stage uses them. The pipeline emits progress through a callback, so the interactive desk can display status without putting terminal-specific code in the research logic.

### Agent responsibilities

| Agent | Role | Used by |
|---|---|---|
| Quant Agent | Summarizes verified metrics without changing their values. | `analyze` |
| Filing Agent | Produces findings tied to sections and evidence from the current 10-K. | `analyze` |
| Diff Agent | Explains selected changes found by the deterministic comparison. | `analyze`, `diff` |
| Analyst Agent | Writes the memo and revises it in response to audit issues. | `analyze` |
| Auditor Agent | Reviews the memo for unsupported claims, evidence, and advisory content. | `analyze` |
| News Agent | Optionally summarizes relevant news since the latest filing date using Google Search grounding. | `analyze` when enabled |
| Ask Agent | Answers follow-up questions from the current analysis context. | Interactive `ask` |

### What the Python layer calculates

The calculators include revenue and earnings growth, profitability margins, free cash flow and conversion, accrual and working-capital trends, leverage and liquidity, capital allocation, valuation multiples, and market-risk measures such as beta, volatility, and drawdown. When enough data is available, Redline also computes peer percentiles and rule-based anomaly flags. Missing or unsupported inputs are reported as unavailable rather than filled in by a model.

The filing diff is also deterministic: it segments and normalizes sections, matches passages across years, and ranks additions, removals, modifications, and moves. Items `1A` and `7` are compared by default; `1C` and `7A` can be selected as well.

### What the checks do—and do not do

- **Diff Verifier:** checks that each explanation refers to a real candidate, quotes text from the correct filing side, uses numbers present in its quotes, and chooses a direction consistent with the diff. It blocks advisory wording.
- **NumberGuard:** checks memo percentages, dollar amounts, multiples, and basis-point figures against computed metrics, XBRL values, filing text, and deterministic insider totals. It also checks for investment-advice phrases.
- **Auditor Agent:** performs a language-model review of the memo and returns structured issues for the revision loop.

These are safeguards, not a guarantee that every statement is correct. The auditor is a language model, and deterministic checks cannot validate every qualitative claim. Verify findings, extracted sections, and citations against the original filing before relying on them.

## Local data and privacy

All configured application paths default to locations inside the project:

| Path | Contents |
|---|---|
| `.redline/data/cache/` | Cached filing pairs used by `diff --raw`. |
| `.redline/data/edgar-data/` and `.redline/data/edgar-cache/` | Local EDGAR library data and cache. |
| `.redline/audit.sqlite3` | Research-run JSON and audit-attempt records. Created when the database is first opened. |
| `exports/` | Markdown memo and JSON audit export files. |
| `.env` | Local API key and settings. This file is ignored by Git; do not commit it. |

The SQLite database stores structured outputs and audit attempts, not the API key. Yahoo price history is fetched on demand; the client does not maintain a separate raw-price archive. Gemini requests require network access and send the relevant prompt context to Google's API. SEC and Yahoo data retrieval also require network access. The default cache, database, and export paths can be changed through the corresponding settings in `.env`.

```mermaid
flowchart LR
    SEC["SEC filings and XBRL"] --> CACHE[".redline/data/<br/>filing and EDGAR caches"]
    CACHE --> RUN["Research result<br/>metrics, findings, memo, audit"]
    YAHOO["Yahoo market history"] --> RUN
    GEMINI["Gemini agent outputs"] --> RUN
    RUN --> DB[".redline/audit.sqlite3"]
    RUN -->|"when export is requested"| FILES["exports/*.md<br/>exports/*.audit.json"]
```

## Tests

```bash
python -m pytest
```

All tests run offline with fake SEC, Yahoo and Gemini responses.

## Project layout

```text
src/redline/
  config.py        .env settings, per-agent models, database paths
  agents/          Gemini agents: quant, filing, diff, analyst, auditor, news, ask
  core/            research.py (5-stage pipeline), audit_loop.py, number_guard.py,
                   diff_verifier.py, export.py, orchestrator.py (CIK review)
  data/            edgar_provider.py, financials.py (XBRL), insiders.py, market_yf.py,
                   calculators.py, text_diff.py, filing_cache.py, sec_edgar.py
  interfaces/      cli.py (entry point), desk.py (interactive rich desk)
  schemas/         filing, quant and memo models
  storage/         audit_store.py (SQLite)
tests/             offline tests
docs/              class_abstract.md
```

## Known limits (Phase 1)

- Annual 10-K data only (no quarterly 10-Q yet).
- Peers come from a small built-in map; name your own with `peers NVDA AMD INTC`.
- yfinance is for personal and academic use only.
- Banks and insurers report differently, so some metrics show `n/a` for them.
