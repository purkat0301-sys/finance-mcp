# Changelog

Dates are Asia/Shanghai.

## [0.2.0] - 2026-11-30
- New tools `day_count` (days and year fraction between two dates) and `accrued_interest` (simple interest = principal x rate x year fraction, exact decimals, rounded once). Conventions: `30/360` (US, YEARFRAC basis 0), `actual/actual`, `actual/360`, `actual/365` (default), `30E/360`.
- `eval/run_eval.py daycount`: 10,000 calls through the server vs LibreOffice `YEARFRAC`, 0 differences (docs/EVAL.md). The protocol check now covers 9 tools and 9 bad calls.
- 18 tests (73 total).

## [0.1.0] - 2026-11-29
- MCP server on stdio with seven tools: pmt, loan_schedule, fv, npv, irr, allocate, vat.
- `finance-mcp tools` and `finance-mcp call` to try a tool without a client.
- Checked through the official SDK against LibreOffice and exact fractions (docs/EVAL.md).
