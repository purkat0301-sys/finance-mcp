"""Check finance-mcp through the real protocol, against LibreOffice Calc and the official MCP Python SDK.

  python eval/run_eval.py calc     --seed 1 --n 1500   every call goes through the server over stdio (MCP SDK client); PMT, FV, NPV, IRR and VAT vs LibreOffice formulas
  python eval/run_eval.py loans    --seed 1 --n 400    loan schedules vs a LibreOffice sheet that applies the same rounding recurrence
  python eval/run_eval.py allocate --seed 1 --n 3000   allocate vs exact fractions (sum, 1-cent bound, equal weights)
  python eval/run_eval.py daycount --seed 1 --n 3000   day_count and accrued_interest vs LibreOffice YEARFRAC (all five bases)
  python eval/run_eval.py protocol                     the SDK client lists tools, validates each input schema, and makes good and bad calls

Needs `mcp` (the official SDK) and `soffice` (LibreOffice) on this machine; neither is a dependency of finance-mcp.
Nothing is labelled by hand. Only counts are printed.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import random
import shutil
import subprocess
import sys
import tempfile
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from xlsx_min import write  # noqa: E402

CSV_FILTER = "csv:Text - txt - csv (StarCalc):44,34,76,1,,0,false,false,false,false,false,-1"


async def with_session(fn):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=sys.executable, args=["-m", "finance_mcp"])
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            return await fn(s)


def lo_csv(rows: list[list], work: Path) -> list[list[str]]:
    write(work / "s.xlsx", rows)
    subprocess.run(["soffice", "--headless", "--convert-to", CSV_FILTER, "--outdir", str(work), str(work / "s.xlsx")], check=True, capture_output=True, timeout=1800)
    return list(csv.reader(open(work / "s-S.csv", encoding="utf-8")))


def fl(s: str):
    try:
        return float(s[:-1]) / 100 if s.endswith("%") else float(s)
    except ValueError:
        return None


def close(a: float, b: float, abs_tol: float, rel: float = 1e-9) -> bool:
    return abs(a - b) <= max(abs_tol, rel * max(abs(a), abs(b)))


def money(rnd: random.Random) -> Decimal:
    return Decimal(rnd.randint(1, 10_000_000)) / 100


def rate(rnd: random.Random) -> Decimal:
    return rnd.choice([Decimal(rnd.randint(0, 2500)) / 100, Decimal(rnd.randint(1, 30)), Decimal("0")])


async def run_calc(seed: int, n: int) -> int:
    rnd = random.Random(seed)
    cases = []  # (tool, args, formula, kind)
    for _ in range(n):
        kind = rnd.choice(["pmt", "pmt", "fv", "npv", "npv0", "irr", "vat_net", "vat_gross"])
        ppy = rnd.choice([1, 2, 4, 12, 12, 26, 52])
        per = rnd.randint(1, 360)
        if kind == "pmt":
            p, r, t, fvv = money(rnd), rate(rnd), rnd.randint(0, 1), rnd.choice([Decimal(0), money(rnd) / 10])
            cases.append(("pmt", {"principal": str(p), "annual_rate_pct": str(r), "periods": per, "periods_per_year": ppy, "future_value": str(fvv), "type": t},
                          f"=PMT({r}/100/{ppy},{per},-{p},{fvv},{t})", kind))
        elif kind == "fv":
            pay, pv, r, t = money(rnd), money(rnd), rate(rnd), rnd.randint(0, 1)
            cases.append(("fv", {"annual_rate_pct": str(r), "periods": per, "periods_per_year": ppy, "payment": str(pay), "present_value": str(pv), "type": t},
                          f"=FV({r}/100/{ppy},{per},-{pay},-{pv},{t})", kind))
        elif kind in ("npv", "npv0"):
            flows = [Decimal(rnd.randint(-500000, 900000)) / 100 for _ in range(rnd.randint(1, 12))]
            r = Decimal(rnd.randint(0, 3000)) / 100
            rng = ",".join(str(f) for f in flows)
            if kind == "npv":
                cases.append(("npv", {"rate_pct": str(r), "cash_flows": [str(f) for f in flows]}, f"=NPV({r}/100,{rng})", kind))
            else:
                rest = f"+NPV({r}/100,{','.join(str(f) for f in flows[1:])})" if len(flows) > 1 else ""
                cases.append(("npv", {"rate_pct": str(r), "cash_flows": [str(f) for f in flows], "first_flow_at_time_zero": True}, f"={flows[0]}{rest}", kind))
        elif kind == "irr":
            k = rnd.randint(2, 10)
            first = -Decimal(rnd.randint(1000, 100000))
            flows = [first] + [Decimal(rnd.randint(0, 40000)) for _ in range(k)]
            if sum(flows) <= 0:
                flows[-1] += -sum(flows) + 1000  # make the total positive so a root exists
            cases.append(("irr", {"cash_flows": [str(f) for f in flows]}, f"=IRR({{{';'.join(str(f) for f in flows)}}})", kind))
        else:
            amt, r = money(rnd), rnd.choice([Decimal(7), Decimal(19), Decimal(20), Decimal("5.5"), Decimal("8.1"), Decimal(25), Decimal("0.5"), Decimal("21")])
            if kind == "vat_net":
                cases.append(("vat", {"amount": str(amt), "rate_pct": str(r), "mode": "net"}, f"=ROUND({amt}*{r}/100,2)", kind))
            else:
                cases.append(("vat", {"amount": str(amt), "rate_pct": str(r), "mode": "gross"}, f"=ROUND({amt}*{r}/(100+{r}),2)", kind))

    async def go(s):
        out = []
        for tool, args, _, _ in cases:
            res = await s.call_tool(tool, args)
            out.append((res.is_error, res.structured_content))
        return out

    got = await with_session(go)
    work = Path(tempfile.mkdtemp(prefix="fmcp-"))
    try:
        lo = [row[0] for row in lo_csv([[c[2]] for c in cases], work)]
    finally:
        shutil.rmtree(work, ignore_errors=True)
    from collections import Counter

    tot, bad, errs = Counter(), Counter(), Counter()
    shown = 0
    for (tool, args, formula, kind), (is_err, sc), l in zip(cases, got, lo):
        tot[kind] += 1
        lv = fl(l)
        if is_err or sc is None:
            errs[kind] += 1
            if lv is not None:
                bad[kind] += 1
                if shown < 5:
                    shown += 1
                    print("  e.g. tool error but LO has a value:", kind, args, "LO:", l)
            continue
        if kind == "pmt":
            ok = lv is not None and close(float(sc["unrounded_payment"]), lv, 2e-6)
        elif kind == "fv":
            ok = lv is not None and close(float(sc["future_value"]), lv, 0.0051)
        elif kind in ("npv", "npv0"):
            ok = lv is not None and close(float(sc["npv"]), lv, 0.0051)
        elif kind == "irr":
            ok = lv is not None and close(float(sc["irr_pct"]), lv * 100, 1e-5, 0)
        else:
            ok = lv is not None and Decimal(sc["vat"]) == Decimal(str(round(lv, 2)))
        if not ok:
            bad[kind] += 1
            if shown < 5:
                shown += 1
                print("  e.g.", kind, args, "LO:", l, "ours:", sc)
    print(f"calls through the server: {len(cases)} (seed {seed})")
    print("per tool (calls / differences): " + ", ".join(f"{k} {tot[k]}/{bad[k]}" for k in sorted(tot)))
    if errs:
        print("tool errors: " + ", ".join(f"{k} {v}" for k, v in sorted(errs.items())))
    return 1 if sum(bad.values()) else 0


def build_blocks(chunk) -> list[list]:
    """One block of 6 columns per loan: A period, B payment, C interest, D principal, E balance after the period.
    Row 1 holds the rounded payment (B1) and the opening balance (E1); period i is on row i + 1."""
    from xlsx_min import col

    maxk = max(c[2] for c in chunk)
    rows: list[list] = [[None] * (6 * len(chunk)) for _ in range(maxk + 1)]
    for b, (p, r, k, ppy) in enumerate(chunk):
        c0 = 6 * b
        rc = f"({r}/100/{ppy})"
        B, C, D, E = (col(c0 + x) for x in (2, 3, 4, 5))
        rows[0][c0 + 1] = f"=ROUND(-PMT({rc},{k},{p}),2)"
        rows[0][c0 + 4] = float(p)
        for i in range(1, k + 1):
            rows[i][c0] = i
            rows[i][c0 + 2] = f"=ROUND({E}{i}*{rc},2)"
            rows[i][c0 + 3] = f"=IF({i}={k},{E}{i},MIN(${B}$1-{C}{i + 1},{E}{i}))"
            rows[i][c0 + 1] = f"={D}{i + 1}+{C}{i + 1}"
            rows[i][c0 + 4] = f"={E}{i}-{D}{i + 1}"
    return rows


async def run_loans(seed: int, n: int) -> int:
    rnd = random.Random(seed)
    loans = [(money(rnd) * rnd.choice([1, 10]), Decimal(rnd.randint(1, 2400)) / 100, rnd.randint(1, 120), rnd.choice([1, 4, 12, 12, 26])) for _ in range(n)]

    async def go(s):
        return [(await s.call_tool("loan_schedule", {"principal": str(p), "annual_rate_pct": str(r), "periods": k, "periods_per_year": ppy, "max_rows": 1200})).structured_content
                for p, r, k, ppy in loans]

    got = await with_session(go)
    work = Path(tempfile.mkdtemp(prefix="fmcp-"))
    cells = diff = bad_loans = 0
    shown = 0
    try:
        for start in range(0, n, 40):
            chunk = loans[start:start + 40]
            table = lo_csv(build_blocks(chunk), work)
            for b, (p, r, k, ppy) in enumerate(chunk):
                srv, c0, loan_bad = got[start + b], 6 * b, False

                def same(server_value: str, sheet_value: str) -> bool:
                    v = fl(sheet_value)
                    return v is not None and Decimal(server_value) == Decimal(str(round(v, 2)))

                cells += 1
                if not same(srv["payment"], table[0][c0 + 1]):
                    diff += 1
                    loan_bad = True
                rows = srv["schedule"]
                for i, row in enumerate(rows, 1):
                    for j, key in enumerate(("payment", "interest", "principal", "balance")):
                        cells += 1
                        if not same(row[key], table[i][c0 + 1 + j]):
                            diff += 1
                            loan_bad = True
                            if shown < 5:
                                shown += 1
                                print("  e.g.", (p, r, k, ppy), "period", i, key, "ours", row[key], "LO", table[i][c0 + 1 + j])
                for key, offset in (("total_paid", 1), ("total_interest", 2)):
                    cells += 1
                    total = sum(Decimal(str(round(fl(table[i][c0 + offset]) or 0, 2))) for i in range(1, len(rows) + 1))
                    if Decimal(srv[key]) != total:
                        diff += 1
                        loan_bad = True
                bad_loans += loan_bad
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f"loan schedules: {n} (seed {seed}); cells compared: {cells}; cells different: {diff}; schedules with any difference: {bad_loans}")
    return 1 if diff else 0


async def run_allocate(seed: int, n: int) -> int:
    rnd = random.Random(seed)
    cases = []
    for _ in range(n):
        amount = Decimal(rnd.randint(-10_000_000, 10_000_000)) / 100
        k = rnd.randint(1, 12)
        weights = [Decimal(rnd.choice([0, 1, 1, 2, 3, 5, 7, 10, 33, 100, 333, 1000])) / rnd.choice([1, 1, 10, 100]) for _ in range(k)]
        if sum(weights) == 0:
            weights[0] = Decimal(1)
        cases.append((amount, weights))

    async def go(s):
        return [(await s.call_tool("allocate", {"amount": str(a), "weights": [str(w) for w in ws]})).structured_content for a, ws in cases]

    got = await with_session(go)
    bad_sum = bad_bound = bad_equal = 0
    for (amount, weights), sc in zip(cases, got):
        parts = [Fraction(x) for x in sc["parts"]]
        total = Fraction(amount)
        wsum = sum(Fraction(w) for w in weights)
        if sum(parts) != total:
            bad_sum += 1
        ideal = [total * Fraction(w) / wsum for w in weights]
        if any(abs(p - i) >= Fraction(1, 100) for p, i in zip(parts, ideal)):
            bad_bound += 1
        if any(w == 0 and p != 0 for w, p in zip(weights, parts)):
            bad_bound += 1
        eq = [p for p, w in zip(parts, weights) if w == weights[0]]
        if eq and max(eq) - min(eq) > Fraction(1, 100):
            bad_equal += 1
    print(f"allocations: {n} (seed {seed}); parts not adding up to the amount: {bad_sum}; a part 1 cent or more from its exact share (or a zero weight paid): {bad_bound}; equal weights differing by more than a cent: {bad_equal}")
    return 1 if bad_sum or bad_bound or bad_equal else 0


N_BAD = 9


async def run_protocol() -> int:
    import jsonschema
    from mcp.shared.exceptions import MCPError

    async def go(s):
        tools = (await s.list_tools()).tools
        valid = errors_ok = 0
        for t in tools:
            jsonschema.Draft202012Validator.check_schema(t.input_schema)
            valid += 1
        r = await s.call_tool("pmt", {"principal": "10000", "annual_rate_pct": "6", "periods": 12})
        good = (not r.is_error) and r.structured_content["payment"] == "860.66"
        for bad in [("pmt", {"principal": "abc", "periods": 12}), ("pmt", {"principal": "1", "periods": 0}), ("pmt", {"principal": "1", "periods": 12, "extra": 1}),
                    ("irr", {"cash_flows": [1, 2, 3]}), ("allocate", {"amount": 1, "weights": [0, 0]}), ("vat", {"amount": 1, "rate_pct": 20, "mode": "x"}),
                    ("npv", {"rate_pct": -100, "cash_flows": [1]}), ("day_count", {"start_date": "2026-02-30", "end_date": "2026-03-01"}),
                    ("accrued_interest", {"principal": 1, "annual_rate_pct": 1, "start_date": "2026-02-01", "end_date": "2026-01-01"})]:
            res = await s.call_tool(*bad)
            errors_ok += bool(res.is_error)
        try:
            await s.call_tool("nope", {})
            unknown = False
        except MCPError:
            unknown = True
        await s.send_ping()
        return len(tools), valid, good, errors_ok, unknown

    n, valid, good, errors_ok, unknown = await with_session(go)
    print(f"tools listed: {n}; input schemas that are valid JSON Schema: {valid}; good call correct: {good}; bad calls reported as tool errors: {errors_ok} of {N_BAD}; unknown tool refused: {unknown}; ping answered")
    return 0 if (valid == n and good and errors_ok == N_BAD and unknown) else 1



def rand_date(rnd: random.Random):
    import calendar
    import datetime as dt
    y, m = rnd.randint(1990, 2060), rnd.randint(1, 12)
    last = calendar.monthrange(y, m)[1]
    return dt.date(y, m, min(rnd.choice([1, 15, 28, 29, 30, 31, last, last, rnd.randint(1, last)]), last))


async def run_daycount(seed: int, n: int) -> int:
    """Dates are biased to month ends, 28/29 February and the 30th/31st, where conventions differ."""
    import datetime as dt
    from collections import Counter

    rnd = random.Random(seed)
    basis = {"30/360": 0, "actual/actual": 1, "actual/360": 2, "actual/365": 3, "30E/360": 4}
    cases = []
    for _ in range(n):
        a = rand_date(rnd)
        b = rnd.choice([rand_date(rnd), a + dt.timedelta(days=rnd.randint(0, 400)), a + dt.timedelta(days=rnd.randint(0, 40)),
                        dt.date(a.year + 1, a.month, min(a.day, 28))])
        conv = rnd.choice(list(basis))
        yf = f"YEARFRAC(DATE({a.year},{a.month},{a.day}),DATE({b.year},{b.month},{b.day}),{basis[conv]})"
        if rnd.random() < 0.5:
            cases.append(("day_count", {"start_date": a.isoformat(), "end_date": b.isoformat(), "convention": conv}, "=" + yf, conv))
        else:
            a, b = min(a, b), max(a, b)
            yf = f"YEARFRAC(DATE({a.year},{a.month},{a.day}),DATE({b.year},{b.month},{b.day}),{basis[conv]})"
            p, r = money(rnd), rate(rnd)
            cases.append(("accrued_interest", {"principal": str(p), "annual_rate_pct": str(r), "start_date": a.isoformat(),
                                               "end_date": b.isoformat(), "convention": conv}, f"={p}*{r}/100*{yf}", conv))

    async def go(s):
        out = []
        for tool, args, _, _ in cases:
            res = await s.call_tool(tool, args)
            out.append((res.is_error, res.structured_content))
        return out

    got = await with_session(go)
    work = Path(tempfile.mkdtemp(prefix="fmcp-"))
    try:
        lo = [row[0] for row in lo_csv([[c[2]] for c in cases], work)]
    finally:
        shutil.rmtree(work, ignore_errors=True)
    tot, bad, cent = Counter(), Counter(), Counter()
    shown = 0
    for (tool, args, _, conv), (is_err, sc), l in zip(cases, got, lo):
        key = f"{tool}:{conv}"
        tot[key] += 1
        lv = fl(l)
        if is_err or sc is None or lv is None:
            ok = False
        elif tool == "day_count":
            ok = close(float(sc["year_fraction"]), lv, 1e-12, 1e-12)
        else:
            ok = close(float(sc["unrounded_interest"]), lv, 1e-6, 1e-12)
            if ok and Decimal(sc["interest"]) != Decimal(str(round(lv + (1e-9 if lv >= 0 else -1e-9), 2))):
                cent[key] += 1  # differs only in the final half-cent rounding of a float
        if not ok:
            bad[key] += 1
            if shown < 5:
                shown += 1
                print("  e.g.", tool, args, "LO:", l, "ours:", sc)
    print(f"calls through the server: {len(cases)} (seed {seed})")
    print("per tool:convention (calls / differences): " + ", ".join(f"{k} {tot[k]}/{bad[k]}" for k in sorted(tot)))
    if cent:
        print("rounded cent differs although the unrounded values agree: " + ", ".join(f"{k} {v}" for k, v in sorted(cent.items())))
    return 1 if sum(bad.values()) else 0

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["calc", "loans", "allocate", "daycount", "protocol"])
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--n", type=int, default=1000)
    a = ap.parse_args()
    if a.what == "calc":
        return asyncio.run(run_calc(a.seed, a.n))
    if a.what == "loans":
        return asyncio.run(run_loans(a.seed, a.n))
    if a.what == "daycount":
        return asyncio.run(run_daycount(a.seed, a.n))
    if a.what == "allocate":
        return asyncio.run(run_allocate(a.seed, a.n))
    return asyncio.run(run_protocol())


if __name__ == "__main__":
    sys.exit(main())
