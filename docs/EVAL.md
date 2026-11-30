# What was measured

Run on 2026-11-29 with `eval/run_eval.py`. Every number below comes from calls made **through the real server over stdio** by the official MCP Python SDK client (mcp 2.3.0), and the expected values come from LibreOffice Calc 25.2.3 (formulas written without cached values, so LibreOffice has to calculate them) or from exact fractions. Neither is a dependency of finance-mcp. Only counts are printed.

## 1. Spreadsheet functions

Random arguments (amounts in cents, rates 0 to 25%, 1 to 360 periods, 1 to 52 payments a year, payments at the start or end) for `pmt`, `fv`, `npv` (both conventions), `irr` and `vat`.

```
calls through the server: 6000 (seed 21)
per tool (calls / differences): fv 705/0, irr 774/0, npv 772/0, npv0 764/0, pmt 1559/0, vat_gross 748/0, vat_net 678/0
```

Tolerances: `pmt` 2e-6 on the unrounded payment, `fv` and `npv` half a cent, `irr` 1e-5 percentage points (LibreOffice's own solver stops near 1e-7), `vat` exact cents against `ROUND(x, 2)`.

## 2. Loan schedules

`loan_schedule` rounds the payment, rounds each period's interest, and lets the last payment clear the balance. A LibreOffice sheet applies **the same recurrence** with `ROUND`, `MIN` and `PMT`; every payment, interest, principal and balance cell, and both totals, are compared.

```
loan schedules: 1000 (seed 21); cells compared: 233544; cells different: 0; schedules with any difference: 0
```

Caveat: the recurrence (round the interest each period, last payment adjusts) is my choice, so this checks the arithmetic and rounding, not that a particular bank uses the same convention.

## 3. allocate

20,000 random splits (amounts from -100,000.00 to 100,000.00, 1 to 12 weights including zeros and fractions) are checked with exact fractions: the parts add up to the amount, no part is 1 cent or more from its exact share, a zero weight gets nothing, and equal weights differ by at most a cent.

```
allocations: 20000 (seed 21); parts not adding up to the amount: 0; a part 1 cent or more from its exact share (or a zero weight paid): 0; equal weights differing by more than a cent: 0
```

These are properties, not a second implementation of the same method.

## 4. Protocol

The SDK client lists the tools, checks every `inputSchema` against the JSON Schema metaschema, makes a good call, seven bad calls and one unknown-tool call, and pings.

```
tools listed: 7; input schemas that are valid JSON Schema: 7; good call correct: True; bad calls reported as tool errors: 7 of 7; unknown tool refused: True; ping answered
```

The SDK first sends a `server/discover` probe (newest protocol era); the server answers "method not found" and the SDK falls back to the `initialize` handshake. That fallback is what was tested; the 2026-07-28 era is not implemented.

## What the harness found

- The first run disagreed with LibreOffice on 172 of 365 `pmt` calls: a balloon (`future_value`) was passed with the wrong sign, so it raised the payment instead of lowering it. Fixed.
- 9 of 757 `irr` calls returned an error where LibreOffice found a rate above 1,000%. The search range now goes to 1,000,000%.

So these are the scores after two fixes, not first-try scores.

## Does the harness detect a wrong rule?

Deliberate bugs, each reverted afterwards (seed 21):

```
balloon sign flipped:                   717 of 1559 pmt calls differ
VAT rounding half-even instead of half-up: 23 VAT calls differ, 303 schedule cells in 5 schedules differ
allocate without the remainder step:    2698 of 3000 allocations do not add up
```

## What this does not show

- It does not show that any of these formulas suit your contract: day-count conventions (actual/365, 30/360), fees, compounding other than per payment period, and tax rules are not modelled.
- `irr` with several roots returns the one nearest the guess; LibreOffice's choice could differ, and the generator mostly makes flows with one sign change.
- Nothing here measures whether a model uses the tools correctly.

## Day counts (0.2.0)

Run on 2026-11-30 (北京时间 13:25), once, on a fresh seed after the code was final, through the server over stdio with the official MCP Python SDK client (mcp 2.3.0). The expected values are LibreOffice Calc 25.2.3 `YEARFRAC(start, end, basis)` formulas, and `principal*rate/100*YEARFRAC(...)` for `accrued_interest`. Dates are biased to the 1st, 15th, 28th to 31st and end of February, where the conventions differ.

```
python eval/run_eval.py daycount --seed 31 --n 10000
calls through the server: 10000 (seed 31)
per tool:convention (calls / differences): accrued_interest:30/360 987/0, accrued_interest:30E/360 1023/0, accrued_interest:actual/360 1034/0, accrued_interest:actual/365 1002/0, accrued_interest:actual/actual 1042/0, day_count:30/360 981/0, day_count:30E/360 1020/0, day_count:actual/360 940/0, day_count:actual/365 1005/0, day_count:actual/actual 966/0
```

Tolerances: year fraction within 1e-12 relative; unrounded interest within 1e-6 absolute or 1e-12 relative. How we got here: during development, seeds 1 to 4 (21,000 direct comparisons, not through the server) found one rule-order difference in US 30/360 (a start on the last day of February and an end on the 31st); the rules now apply in YEARFRAC's order. Seed 31 was not used before this run.

The protocol check now covers 9 tools: `tools listed: 9; input schemas that are valid JSON Schema: 9; good call correct: True; bad calls reported as tool errors: 9 of 9; unknown tool refused: True; ping answered`.

Caveat: LibreOffice is the only oracle. Excel was not run; US 30/360 in particular has variants (YEARFRAC basis 0 versus `DAYS360`), and this tool follows YEARFRAC.

