> **Does your AI agent still do loan, VAT and cost-split arithmetic in its head?**
> finance-mcp is a small MCP server that gives it exact decimal tools instead: loan payments and schedules, NPV, IRR, future value, VAT, interest between two dates under a day-count convention, and splitting a sum to the cent. No network, no files, zero dependencies.

<div align="center">

# finance-mcp

**Exact money arithmetic for AI agents, checked through the real protocol.**

[![CI](https://github.com/purkat0301-sys/finance-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/purkat0301-sys/finance-mcp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](pyproject.toml)
[![Dependencies: 0](https://img.shields.io/badge/dependencies-0-brightgreen.svg)](pyproject.toml)

<img src="docs/loan.svg" alt="finance-mcp call printing the first three rows of a 12-month loan schedule" width="700">

<sub>Real output on made-up numbers, made with <a href="https://github.com/purkat0301-sys/readme-shots">readme-shots</a>.</sub>

</div>

---

## Why

Language models are good at deciding that a loan payment or a VAT split is needed and unreliable at computing it: a rounding slip of one cent, a balloon with the wrong sign, a split of 100.00 into three parts that adds up to 99.99. These tools do the arithmetic with `Decimal`, return amounts as strings so no digit is lost, and say so plainly when an argument is wrong so the model can correct it.

## Quick start

```bash
pip install git+https://github.com/purkat0301-sys/finance-mcp
```

Add it to an MCP client (stdio), for example in a client's `mcpServers` config ([examples/mcp-config.json](examples/mcp-config.json)):

```json
{ "mcpServers": { "finance": { "command": "finance-mcp" } } }
```

Try a tool without any client:

```bash
finance-mcp tools
finance-mcp call vat '{"amount":"119.00","rate_pct":19,"mode":"gross"}'
finance-mcp call allocate '{"amount":"100.00","weights":[1,1,1]}'
```

## Tools

| Tool | What it does |
|---|---|
| `pmt` | Level payment for a loan (rate, periods, payments per year, optional balloon, payment at start or end). |
| `loan_schedule` | Schedule in whole cents: rounded payment, rounded interest each period, last payment clears the balance. Totals plus the first `max_rows` rows. |
| `fv` | Future value of regular payments and a starting amount. |
| `npv` | Net present value; the first flow is discounted one period like spreadsheet NPV, or set `first_flow_at_time_zero`. |
| `irr` | Internal rate of return, searched from -99.99% to 1,000,000%; with several roots, the one nearest the guess. |
| `allocate` | Split an amount by weights so the parts add up exactly (largest remainder, ties to the earlier weight). |
| `vat` | Net, VAT and gross from a net or a gross amount, VAT rounded half away from zero. |
| `day_count` | Days and year fraction between two dates: `30/360` (US), `actual/actual`, `actual/360`, `actual/365`, `30E/360`, the same as spreadsheet `YEARFRAC` bases 0 to 4. |
| `accrued_interest` | Simple interest between two dates under one of those conventions, exact decimals, rounded once at the end. Ask: *"Interest on 250,000 at 4.2% from 3 March to 17 August, actual/360?"* |

Every tool is read-only and offline. Bad arguments come back as a tool error with a message (for example "periods must be between 1 and 1200"), not a protocol error. Numbers can be JSON numbers or strings; use strings for exact digits. Limits: 1,200 periods, 1,000 cash flows, magnitudes up to 1e15.

<div align="center"><img src="docs/allocate.svg" alt="finance-mcp allocate splitting 100.00 three ways into 33.34, 33.33 and 33.33" width="600"></div>

## What was measured

[docs/EVAL.md](docs/EVAL.md) has the numbers. Every call goes through the server over stdio using the official MCP Python SDK as the client.

- **6,000 calls** to `pmt`, `fv`, `npv`, `irr` and `vat` compared with LibreOffice Calc formulas: **0 differences**, after two bugs the first run found (a balloon with the wrong sign, and an IRR search range that stopped at 1,000%).
- **1,000 loan schedules** (233,544 cells) compared with a LibreOffice sheet using the same rounding recurrence: **0 cells differ**. The recurrence is my design choice, so this checks the arithmetic, not that your lender rounds the same way.
- **20,000 allocations** checked with exact fractions: the parts always add up to the amount and stay within a cent of their exact share.
- **10,000 calls** to `day_count` and `accrued_interest` (dates biased to month ends and 28/29 February) compared with LibreOffice `YEARFRAC` in all five bases: **0 differences**.
- The SDK client validates all 9 input schemas and gets tool errors for 9 of 9 bad calls.
- The harness is not blind: a flipped balloon sign, half-even VAT rounding and an allocation without its remainder step were each caught. 73 unit tests, on Python 3.10 to 3.13.

## Limits

- Arithmetic only: no fees, variable rates, tax rules or currencies. Day counts apply to `day_count` and `accrued_interest` (simple interest); `loan_schedule` still uses equal periods. Check a lender's conventions before relying on a schedule.
- The server speaks the handshake-era MCP versions (2024-11-05 to 2025-11-25) over stdio. The newer discover-based era is not implemented; the official SDK falls back correctly, other clients are untested.
- It does not verify that a model passes the right numbers.

## Compared with other options

- A spreadsheet or a Python REPL tool gives the same answers if the model writes the right formula; this exposes a fixed set so there is nothing to get wrong. Not run as an alternative.
- A GitHub search on 2026-11-29 for MCP loan and finance calculators found one small project; I did not run it and make no claim about it.

## Develop

```bash
python -m pip install -r requirements-dev.txt -e .
python -m pytest
```

`eval/` needs the `mcp` SDK and LibreOffice and is not run in CI. Dependencies are pinned in `requirements-dev.txt`, and the workflow actions are pinned to commit SHAs. Plan: [ROADMAP.md](ROADMAP.md). Changes: [CHANGELOG.md](CHANGELOG.md).

## Related spreadsheets

Need a planning spreadsheet rather than an MCP server? Get the free spreadsheet: [Landed Cost Quick Check](https://purkat.gumroad.com/l/cbckzg) (10 SKUs; enter $0 at checkout). LibreOffice-tested; Excel/Google Sheets not yet verified.

Paid planning sheets in the same store, for importers and shops (not a substitute for these tools): [Landed Cost & Profit Calculator for Importers](https://purkat.gumroad.com/l/hcboye) ($12.99) and the [set of 3](https://purkat.gumroad.com/l/klgdrt) ($18.99). This server is free and complete without them.

## License

MIT, see [LICENSE](LICENSE).
