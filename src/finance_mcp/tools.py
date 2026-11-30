"""Tool definitions: JSON schemas, argument checking, and the call into money.py."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any, Callable

import datetime as dt

from . import daycount, money

MAX_ABS = Decimal("1e15")
MAX_TEXT = 40


class ToolError(ValueError):
    """A bad argument. Reported to the model as a tool error it can correct, not as a protocol error."""


def num(args: dict, key: str, default: Any = None, *, positive: bool = False, minimum: Decimal | None = None) -> Decimal:
    if key not in args or args[key] is None:
        if default is None:
            raise ToolError(f"missing argument: {key}")
        return Decimal(str(default))
    v = args[key]
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise ToolError(f"{key} must be a number or a numeric string")
    s = repr(v) if isinstance(v, float) else str(v).strip()
    if len(s) > MAX_TEXT:
        raise ToolError(f"{key} is too long")
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ToolError(f"{key}: {s!r} is not a number") from None
    if not d.is_finite():
        raise ToolError(f"{key} must be finite")
    if abs(d) > MAX_ABS:
        raise ToolError(f"{key} is out of range (above 1e15)")
    if positive and d <= 0:
        raise ToolError(f"{key} must be positive")
    if minimum is not None and d < minimum:
        raise ToolError(f"{key} must be at least {minimum}")
    return d


def integer(args: dict, key: str, default: int | None = None, lo: int = 1, hi: int = money.MAX_PERIODS) -> int:
    v = args.get(key)
    if v is None:
        if default is None:
            raise ToolError(f"missing argument: {key}")
        return default
    if isinstance(v, bool) or not (isinstance(v, int) or (isinstance(v, float) and v.is_integer()) or (isinstance(v, str) and v.strip().lstrip("-").isdigit())):
        raise ToolError(f"{key} must be a whole number")
    n = int(v)
    if not lo <= n <= hi:
        raise ToolError(f"{key} must be between {lo} and {hi}")
    return n


def numlist(args: dict, key: str, lo: int = 1) -> list[Decimal]:
    v = args.get(key)
    if not isinstance(v, list) or not lo <= len(v) <= money.MAX_FLOWS:
        raise ToolError(f"{key} must be a list of {lo} to {money.MAX_FLOWS} numbers")
    return [num({"x": x}, "x") for x in v]


def s(d: Decimal, places: int | None = 2) -> str:
    """Decimal to a plain string (never exponent notation)."""
    return format(money.q(d, places) if places is not None else d, "f")


def t_pmt(a: dict) -> dict:
    n = integer(a, "periods")
    per_year = integer(a, "periods_per_year", 12, 1, 366)
    r = money.periodic_rate(num(a, "annual_rate_pct", 0), per_year)
    when = integer(a, "type", 0, 0, 1)
    p = money.pmt(r, n, num(a, "principal"), -num(a, "future_value", 0), when)  # a balloon still owed at the end lowers the payment
    return {"payment": s(-p, 2), "unrounded_payment": s(-p, 6), "note": "positive number = amount to pay each period; type 0 = end of period, 1 = start"}


def t_fv(a: dict) -> dict:
    n = integer(a, "periods")
    per_year = integer(a, "periods_per_year", 12, 1, 366)
    r = money.periodic_rate(num(a, "annual_rate_pct", 0), per_year)
    v = money.fv(r, n, -num(a, "payment", 0), -num(a, "present_value", 0), integer(a, "type", 0, 0, 1))
    return {"future_value": s(v, 2)}


def t_npv(a: dict) -> dict:
    flows = numlist(a, "cash_flows")
    r = num(a, "rate_pct", minimum=Decimal(-99)) / 100
    first = bool(a.get("first_flow_at_time_zero", False))
    return {"npv": s(money.npv(r, flows, first), 2), "convention": "first flow at time 0, undiscounted" if first else "first flow discounted one period (spreadsheet NPV)"}


def t_irr(a: dict) -> dict:
    flows = numlist(a, "cash_flows", 2)
    try:
        r = money.irr(flows, float(num(a, "guess", 0.1)))
    except ValueError as exc:
        raise ToolError(str(exc)) from None
    return {"irr_pct": f"{r * 100:.8f}", "note": "first flow at time 0; if several rates qualify the one nearest the guess is returned"}


def t_allocate(a: dict) -> dict:
    dec = integer(a, "decimals", 2, 0, 8)
    try:
        parts = money.allocate(num(a, "amount"), numlist(a, "weights"), dec)
    except ValueError as exc:
        raise ToolError(str(exc)) from None
    return {"parts": [s(p, dec) for p in parts], "total": s(sum(parts, Decimal(0)), dec)}


def t_vat(a: dict) -> dict:
    mode = a.get("mode", "net")
    if mode not in ("net", "gross"):
        raise ToolError("mode must be 'net' or 'gross'")
    dec = integer(a, "decimals", 2, 0, 8)
    try:
        r = money.vat(num(a, "amount"), num(a, "rate_pct", minimum=Decimal(-99)), mode, dec)
    except ValueError as exc:
        raise ToolError(str(exc)) from None
    return {k: s(v, dec) for k, v in r.items()}


def t_loan(a: dict) -> dict:
    n = integer(a, "periods")
    per_year = integer(a, "periods_per_year", 12, 1, 366)
    pay = num(a, "payment", positive=True) if a.get("payment") is not None else None
    max_rows = integer(a, "max_rows", 12, 0, money.MAX_PERIODS)
    try:
        r = money.loan(num(a, "principal", positive=True), num(a, "annual_rate_pct", 0, minimum=Decimal(0)), n, per_year, pay)
    except ValueError as exc:
        raise ToolError(str(exc)) from None
    rows = [{"period": k, "payment": s(p), "interest": s(i), "principal": s(pr), "balance": s(b)} for k, p, i, pr, b in r["rows"][:max_rows]]
    return {"payment": s(r["payment"]), "periods": r["periods"], "last_payment": s(r["last_payment"]), "total_paid": s(r["total_paid"]),
            "total_interest": s(r["total_interest"]), "schedule": rows, "schedule_truncated": len(r["rows"]) > max_rows}


def date_arg(args: dict, key: str) -> dt.date:
    v = args.get(key)
    if not isinstance(v, str):
        raise ToolError(f"missing argument: {key} (YYYY-MM-DD)")
    d = None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v.strip()):
        try:
            d = dt.date.fromisoformat(v.strip())
        except ValueError:
            d = None
    if d is None:
        raise ToolError(f"{key} must be a date written YYYY-MM-DD, got {v[:20]!r}")
    if not 1900 <= d.year <= 9999:
        raise ToolError(f"{key} must be in the years 1900 to 9999")
    return d


def _convention(a: dict) -> str:
    c = a.get("convention", "actual/365")
    if c not in daycount.CONVENTIONS:
        raise ToolError(f"convention must be one of {', '.join(daycount.CONVENTIONS)}")
    return c


def _frac(f) -> str:
    """Exact Fraction as a 15-decimal string."""
    with localcontext() as c:
        c.prec = money.PREC
        return s(Decimal(f.numerator) / Decimal(f.denominator), 15)


def t_day_count(a: dict) -> dict:
    conv = _convention(a)
    start, end = date_arg(a, "start_date"), date_arg(a, "end_date")
    days, frac = daycount.day_count(start, end, conv)
    return {"days": days, "actual_days": abs((end - start).days), "year_fraction": _frac(frac), "convention": conv,
            "yearfrac_basis": daycount.CONVENTIONS[conv], "note": "same as spreadsheet YEARFRAC(start, end, basis); dates in either order"}


def t_accrued(a: dict) -> dict:
    conv = _convention(a)
    start, end = date_arg(a, "start_date"), date_arg(a, "end_date")
    if end < start:
        raise ToolError("end_date must not be before start_date")
    principal = num(a, "principal")
    rate = num(a, "annual_rate_pct", minimum=Decimal(-99))
    dec = integer(a, "decimals", 2, 0, 8)
    days, frac = daycount.day_count(start, end, conv)
    with localcontext() as c:
        c.prec = money.PREC
        interest = principal * rate / 100 * Decimal(frac.numerator) / Decimal(frac.denominator)
    return {"interest": s(interest, dec), "unrounded_interest": s(interest, 10), "days": days, "year_fraction": _frac(frac),
            "convention": conv, "note": "simple interest = principal x rate x year fraction; rounded half away from zero once, at the end"}


def _schema(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


NUM = {"type": ["number", "string"]}
NUMS = {"type": "array", "items": NUM}
DATE = {"type": "string", "description": "YYYY-MM-DD"}
CONV = {"type": "string", "enum": list(daycount.CONVENTIONS),
        "description": "Day-count convention (default actual/365). 30/360 = US (YEARFRAC basis 0), actual/actual = basis 1, "
                       "actual/360 = basis 2, actual/365 = basis 3, 30E/360 = European (basis 4)."}
PER_YEAR = {"type": "integer", "minimum": 1, "maximum": 366, "description": "Payments per year (12 = monthly)."}

TOOLS: dict[str, tuple[str, dict, Callable[[dict], dict]]] = {
    "pmt": ("Level payment for a loan: the amount to pay each period so that the principal is repaid with interest over the given number of periods. Exact decimal arithmetic.",
            _schema({"principal": NUM, "annual_rate_pct": {**NUM, "description": "Nominal annual rate in percent, e.g. 6 for 6%."}, "periods": {"type": "integer", "minimum": 1, "maximum": money.MAX_PERIODS},
                     "periods_per_year": PER_YEAR, "future_value": {**NUM, "description": "Balloon left unpaid at the end (default 0)."}, "type": {"type": "integer", "enum": [0, 1], "description": "0 = pay at period end (default), 1 = at the start."}},
                    ["principal", "periods"]), t_pmt),
    "loan_schedule": ("Amortisation schedule in whole cents: rounded payment, rounded interest each period, the last payment clears the balance. Returns totals and the first max_rows rows.",
                      _schema({"principal": NUM, "annual_rate_pct": NUM, "periods": {"type": "integer", "minimum": 1, "maximum": money.MAX_PERIODS}, "periods_per_year": PER_YEAR,
                               "payment": {**NUM, "description": "Fix the payment instead of computing it."}, "max_rows": {"type": "integer", "minimum": 0, "maximum": money.MAX_PERIODS, "description": "Rows to return (default 12)."}},
                              ["principal", "periods"]), t_loan),
    "fv": ("Future value of regular payments plus a present amount at a fixed rate. Payments and present value are positive amounts you put in; the result is what it grows to.",
           _schema({"annual_rate_pct": NUM, "periods": {"type": "integer", "minimum": 1, "maximum": money.MAX_PERIODS}, "periods_per_year": PER_YEAR, "payment": NUM, "present_value": NUM,
                    "type": {"type": "integer", "enum": [0, 1]}}, ["periods"]), t_fv),
    "npv": ("Net present value of a list of cash flows at a discount rate. By default the first flow is discounted one period, as spreadsheet NPV does; set first_flow_at_time_zero to leave it undiscounted.",
            _schema({"rate_pct": NUM, "cash_flows": NUMS, "first_flow_at_time_zero": {"type": "boolean"}}, ["rate_pct", "cash_flows"]), t_npv),
    "irr": ("Internal rate of return of periodic cash flows (first flow at time 0). Needs at least one positive and one negative flow.",
            _schema({"cash_flows": NUMS, "guess": NUM}, ["cash_flows"]), t_irr),
    "allocate": ("Split an amount in proportion to weights so that the parts add up to the amount to the cent (largest-remainder rounding). Use it for splitting costs, fees or discounts across lines.",
                 _schema({"amount": NUM, "weights": NUMS, "decimals": {"type": "integer", "minimum": 0, "maximum": 8}}, ["amount", "weights"]), t_allocate),
    "vat": ("Split an amount into net, VAT and gross at a rate, rounding VAT half away from zero. mode 'net': the amount excludes VAT; 'gross': it includes VAT.",
            _schema({"amount": NUM, "rate_pct": NUM, "mode": {"type": "string", "enum": ["net", "gross"]}, "decimals": {"type": "integer", "minimum": 0, "maximum": 8}}, ["amount", "rate_pct"]), t_vat),
    "day_count": ("Days and year fraction between two dates under a day-count convention (30/360, actual/actual, actual/360, actual/365, 30E/360), matching spreadsheet YEARFRAC.",
                  _schema({"start_date": DATE, "end_date": DATE, "convention": CONV}, ["start_date", "end_date"]), t_day_count),
    "accrued_interest": ("Simple interest on a principal between two dates under a day-count convention: principal x annual rate x year fraction, exact decimals, rounded once at the end. Use it for interest on a deposit, a late invoice or a loan for part of a period.",
                         _schema({"principal": NUM, "annual_rate_pct": {**NUM, "description": "Annual rate in percent, e.g. 6 for 6%."}, "start_date": DATE, "end_date": DATE,
                                  "convention": CONV, "decimals": {"type": "integer", "minimum": 0, "maximum": 8}}, ["principal", "annual_rate_pct", "start_date", "end_date"]), t_accrued),
}
