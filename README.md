# Redline

**Multi-agent equity research and compliance auditor.** Redline pulls official SEC EDGAR filings and computes every financial number in plain Python. Google Gemini agents do the reading and writing, and an adversarial Compliance Auditor rejects any memo that contains numbers or claims it can't verify.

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
cp .env.example .env
```

Then open `.env` and fill in at least `GEMINI_API_KEY` and `SEC_IDENTITY_EMAIL`.

| Variable | Purpose | Default |
|---|---|---|
| `GEMINI_API_KEY` | Your Gemini API key (**required**) | none |
| `GEMINI_MODEL_AUDITOR` | Model for the Compliance Auditor | `gemini-4-hydrogen` |
| `GEMINI_MODEL_ANALYST` | Model for the Lead Analyst and `ask` | `gemini-3.8-flash` |
| `GEMINI_MODEL_FILING` | Model for the Filing and Diff agents | `gemini-3.8-flash` |
| `GEMINI_MODEL_QUANT` | Model for the Quant Agent | `gemini-3.5-flash-lite` |
| `GEMINI_MODEL_NEWS` | Model for the Google Search news brief | `gemini-3.5-flash-lite` |
| `GEMINI_FALLBACK_MODEL` | Used automatically on rate limits or an unavailable model | `gemini-3.5-flash-lite` |
| `GEMINI_MODEL` | Optional: forces one model for every agent | blank |
| `REDLINE_USE_SEARCH` | Google Search grounding for post-filing news | `true` |
| `SEC_IDENTITY_EMAIL` | Your contact email for SEC requests (**required**) | none |
| `SEC_USER_AGENT` | Optional; built from the email if blank | auto |
| `REDLINE_DB_PATH` | **SQLite database** for every run and audit attempt | `.redline/audit.sqlite3` |
| `REDLINE_DATA_DIR` | Cache for downloaded filings (inside the project) | `.redline/data` |
| `REDLINE_EXPORT_DIR` | Where `export` writes memos | `exports` |
| `REDLINE_MAX_AUDIT_ATTEMPTS` | First audit plus revisions | `3` |
| `REDLINE_HISTORY_YEARS` | Years of 10-K financials | `5` |

The database file is created automatically the first time you run `analyze` or `check`.

**Free tier:** the client waits and retries (5s, 10s, 20s) when Gemini returns a rate-limit error. If a model's quota is used up or the model isn't available to your key, it switches to `GEMINI_FALLBACK_MODEL`. Check your limits at <https://aistudio.google.com/rate-limit>.

## First run: check your setup

```bash
redline check
```

This tests your `.env` values, makes a tiny call to each Gemini model, looks up AAPL on SEC EDGAR, fetches Yahoo prices and opens the database. Fix anything marked FAIL before running `analyze`.

## Use it

Interactive research desk:

```bash
redline
```

| Command | What it does |
|---|---|
| `analyze NVDA [AMD INTC]` | Full audited 5-stage pipeline: verified metrics, flags, 8-section memo, audit status. Optional peers |
| `diff NVDA` | Redlines Items 1A and 7 against last year's 10-K and has Gemini explain the top changes, each verified |
| `peers NVDA AMD INTC AVGO` | Margins, ROIC, leverage and multiples vs peers with percentile ranks |
| `insider NVDA` | Form 4 open-market buys/sells (last 180 days) and recent 8-K filings |
| `compare AMD NVDA` | Side-by-side verified metrics |
| `ask what changed in the risk factors?` | Answered only from the last analysis |
| `audit` | Every audit attempt, its issues, and the filing evidence |
| `export` | Writes `exports/<TICKER>-<time>.md` and `.audit.json` |
| `history` | Past runs stored in the SQLite database |
| `check` | Setup test (see above) |

One-shot commands work too: `redline analyze NVDA --export`, `redline peers NVDA AMD`, `redline diff AAPL --section 1A`, `redline diff AAPL --raw` (cached, offline), and the original filing-only review `redline 0000320193` (by CIK).

Set `REDLINE_DEBUG=1` to print full tracebacks.

## How it works

```
Stage 0  data/ (no LLM)       edgartools: 10-K Items 1/1A/7/1C/7A, XBRL company facts,
                              Form 4, 8-K · yfinance prices · calculators.py computes everything
Stage 1  Quant Agent          explains the verified metrics
Stage 2  Filing Agent         cited findings from the latest 10-K
         Diff Agent           explains the text_diff redline; diff_verifier checks quotes,
                              numbers, direction and advice
Stage 3  Analyst Agent        8-section memo (+ Google Search news brief)
Stage 4  Auditor Agent        LLM review + NumberGuard (Python). FAIL -> revise, up to 3 attempts
```

Every structured call sends a JSON Schema generated from the Pydantic models, and the reply is validated before the next stage uses it.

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
