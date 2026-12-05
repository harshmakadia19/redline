# Redline: SEC 10-K Disclosure Review

Redline is an educational prototype that combines public SEC filing data,
deterministic financial calculations, and structured generative-AI analysis to
support review of annual reports. The system retrieves recent 10-K filings,
extracts item sections, and produces evidence-linked disclosure findings and
quantitative summaries. An analyst agent assembles the results into a memo,
while an auditor agent checks the memo against the source filing and computed
metrics. When issues are found, a bounded revision loop records each audit
attempt in a local SQLite database. Yahoo Finance history and deterministic
revenue-growth, margin, liquidity, and leverage calculations provide additional
quantitative context. The prototype offers a terminal interface and an offline
test suite built around fake external responses. It is intended for classroom
demonstration, not as investment, legal, or accounting advice; AI-generated
analysis requires human verification against the original filing.
