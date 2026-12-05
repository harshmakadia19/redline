# Redline

Redline is an educational prototype for reviewing SEC 10-K disclosures. It
retrieves a recent filing, extracts item sections, produces evidence-linked
findings and quantitative summaries, then audits the resulting memo with a
bounded analyst/auditor loop.

This project is not investment, legal, or accounting advice. AI-generated
content can be incomplete or incorrect; review every result against the source
filing before relying on it.

## Requirements

- Python 3.11 or newer
- A Google Gemini API key and a model available to your account
- An SEC-compliant user-agent value containing your application name and
  contact information

## Install

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

## Configure

Create a local `.env` file from the example:

```bash
cp .env.example .env
```

Set these values in `.env`:

| Variable | Purpose |
| --- | --- |
| `GEMINI_API_KEY` | API key used by the Gemini agents |
| `GEMINI_MODEL` | Gemini model name available to your account |
| `SEC_IDENTITY_EMAIL` | Valid contact email used by edgartools for SEC requests |
| `SEC_USER_AGENT` | Application name and a valid contact, for example `Redline Class Project (contact: you@example.edu)` |
| `REDLINE_DATA_DIR` | Configured local data directory (default: `.redline/data`) |
| `REDLINE_DB_PATH` | SQLite audit database path (default: `.redline/audit.sqlite3`) |

Never commit `.env` or put API credentials in source code. `.env` and the
default `.redline/` data directory are ignored by Git.
The configured data directory must remain inside this repository.

## Run the CLI

Analyze the latest recent 10-K for a CIK:

```bash
python -m redline.interfaces.cli 0000320193
```

Compare the two latest 10-K filings for a ticker. The first run fetches and
caches Items 1A, 7, 1C, and 7A; Items 1A and 7 are compared by default:

```bash
python -m redline.interfaces.cli diff AAPL
python -m redline.interfaces.cli diff AAPL --section 1A --section 7A
```

After a filing pair is cached, `--raw` reads only local files and makes no SEC
or Gemini requests:

```bash
python -m redline.interfaces.cli diff AAPL --raw --top 10
```

This milestone reports deterministic text changes only; Gemini explanations
and auditor review will be added in a later implementation batch. SEC retrieval
requires a real `SEC_IDENTITY_EMAIL`; the example value in `.env` is a
placeholder.

Write the full memo and final audit result as JSON and set the audit/revision
limit explicitly:

```bash
python -m redline.interfaces.cli 0000320193 \
  --max-audit-attempts 3 \
  --output results/apple-review.json
```

The CLI prints a concise summary and findings. It exits with status `0` when
the audit passes and `1` when the bounded audit loop ends without a pass. SEC
and Gemini requests require network access; Gemini usage may incur charges.

## What it includes

- Pydantic schemas for filings, quantitative reports, and analysis memos.
- SEC submissions lookup, edgartools 10-K retrieval, and local filing cache.
- Deterministic 10-K Item 1A/7 redlining with optional Items 1C/7A.
- Yahoo Finance history retrieval and deterministic revenue-growth, net-margin,
  current-ratio, and debt-to-equity calculations.
- Gemini filing, quant, analyst, and auditor agents using structured outputs.
- A three-attempt-by-default audit/revision loop and append-only SQLite attempt
  records. The store persists memo and audit results, not prompts or API keys.
- An offline test suite that uses fake SEC, market-data, and Gemini responses;
  tests do not make network calls.

The SEC HTML section extractor is intentionally lightweight and may not handle
every filing layout. Check extracted sections and citations against the source
document.

## Tests

Run the offline suite from the repository root:

```bash
python -m pytest
```

## Project layout

```text
src/redline/
  agents/       Gemini filing, quant, analyst, and auditor agents
  core/         Orchestration and bounded audit loop
  data/         SEC, Yahoo Finance, and deterministic calculations
  interfaces/   Terminal CLI
  schemas/      Filing, quant, and memo models
  storage/      SQLite audit-attempt store
tests/          Offline tests
docs/           Class project abstract
```

See [the class abstract](docs/class_abstract.md) for a concise project
description.
