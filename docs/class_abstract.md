# Redline: Multi-Agent Equity Research & Compliance Auditor

**Intro to Artificial Intelligence, Final Project (UNC Charlotte)**

## Abstract (submission version, 249 words)

Large language models are increasingly used to research public companies, yet they fail in exactly the ways finance cannot tolerate: they miscalculate ratios, state "facts" that appear in no source document, and drift into personalized buy or sell advice. Institutional research platforms that avoid these problems cost $10,000 or more per seat each year, so students and retail investors are left reading 10-K filings by hand or trusting an unreliable chatbot. The same reliability gap is a major reason financial firms hesitate to put AI into real workflows, where every figure needs an audit trail.

Redline addresses this with a hybrid architecture that separates deterministic computation from language-model reasoning. A Python data layer pulls official SEC EDGAR filings through edgartools: five years of XBRL financial statements, the two latest 10-K reports, Form 4 insider trades, and 8-K events. Plain Python computes every ratio, growth rate and risk statistic. Four specialized Google Gemini agents then work only on those verified facts. A Quant Agent explains the metrics, a Filing Agent extracts evidence-cited findings and explains a year-over-year redline of the risk factors, a Lead Analyst writes a balanced eight-section memo, and an adversarial Compliance Auditor reviews it. A software check rejects any figure in the memo that does not match a verified number and blocks investment advice, so a rejected draft is revised up to two times. Every run is stored in a SQLite audit database and can be exported as a Markdown memo with a machine-readable JSON audit trail.

---

## Extended description (for the project report)

### 1. Problem and motivation

Generative AI is fluent but not reliable. In equity research the main failure modes are:

1. **Arithmetic errors.** LLMs predict text and do not calculate. A model asked for a gross margin may write a plausible but wrong percentage.
2. **Ungrounded claims.** A model can attribute a statement to a 10-K that the filing never makes.
3. **Advice drift.** Without guardrails, a model slides from analysis into "this stock is a buy," which is personalized investment advice.

Redline treats these as engineering constraints rather than prompt-writing problems.

### 2. Architecture: a 5-stage pipeline

| Stage | Component | Uses an LLM? | Output |
|---|---|---|---|
| 0 | Data layer: edgartools (10-K text, XBRL company facts, Form 4, 8-K), yfinance prices | No | Filing records, multi-year financial table, market data |
| 0 | `calculators.py`: profitability, earnings quality, leverage and liquidity, capital allocation, valuation, risk (Beta, volatility, drawdown, Sharpe), peer percentiles, rule-based anomaly flags | No | `QuantSnapshot` of verified metrics |
| 1 | Quant Agent | Yes | Plain-English reading of the metrics, never changing them |
| 2 | Filing Agent and Diff Agent | Yes | Findings that cite a 10-K section, and explanations of what changed in Item 1A and Item 7 since last year |
| 3 | Lead Analyst Agent (+ optional Google Search grounding for post-filing news) | Yes | Eight-section research memo |
| 4 | Compliance Auditor Agent + deterministic NumberGuard | Yes + No | PASS, or REVISE with instructions (up to 3 attempts in total) |

All agents return **structured JSON** that is validated against Pydantic schemas, so every hand-off between stages is typed and checked.

### 3. Hallucination controls

- **Zero LLM math.** Gemini receives pre-formatted numbers (for example `"gross_margin": "45.2%"`) and is told to copy them exactly.
- **NumberGuard.** Before the memo is accepted, Python extracts every percentage, multiple, basis-point and dollar figure. Each one must match a verified metric, a raw XBRL value, or a number printed in the filing itself. A planted "61.3%" fails even if the LLM auditor is fooled.
- **Quote verification for the redline.** Every explanation of a risk-factor change must quote the filing word for word. Its direction (new, escalated, removed) must agree with the deterministic diff, and it may only contain numbers that appear in its quotes.
- **Non-advisory checks.** Pattern checks plus the auditor reject buy, sell or hold language and price targets.
- **Audit trail.** Each audit attempt, issue and revision is stored in SQLite (`REDLINE_DB_PATH`), and each run can be exported as JSON.

### 4. AI concepts demonstrated

Multi-agent orchestration, structured output with JSON schemas, long-context document analysis, retrieval of primary sources, grounding with Google Search, and an adversarial generate-critique-revise loop with a bounded number of iterations. The project also shows the hybrid symbolic-plus-neural design principle: use deterministic code where correctness can be proven, and use the language model only where judgment and language are needed.

### 5. Evaluation

An offline test suite (`pytest`) uses fake SEC, market and Gemini responses. It verifies every calculator against hand-worked numbers and checks that planted fake numbers and advice are always caught. It also checks that the revision loop corrects a planted error and stops at its attempt limit, that each agent uses its configured model, and that the client recovers from free-tier rate limits.

### 6. Limitations and future work

Phase 1 uses annual 10-K data only and a hand-made peer list, and it relies on yfinance, which is for academic use. Phase 2 will wrap the same orchestrator in a FastAPI web service. Phase 3 will swap in a licensed market-data provider and add watchlist alerts when a tracked company files new risk disclosures.

*Redline produces impersonal, educational research from public filings. It is not investment advice.*
