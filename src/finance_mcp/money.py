"""Exact money arithmetic on Decimal. Every function takes and returns Decimal or lists of them."""

from __future__ import annotations

import math
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal, localcontext

PREC = 60
ONE = Decimal(1)
ZERO = Decimal(0)
MAX_PERIODS = 1200
MAX_FLOWS = 1000


def q(x: Decimal, decimals: int = 2) -> Decimal:
    """Round half away from zero to `decimals` places, as spreadsheets and invoices do."""
    with localcontext() as c:
        c.prec = PREC
        return x.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)


def periodic_rate(annual_pct: Decimal, per_year: int) -> Decimal:
    with localcontext() as c:
        c.prec = PREC
        return annual_pct / 100 / per_year


def _growth(r: Decimal, n: int) -> Decimal:
    with localcontext() as c:
        c.prec = PREC
        return (ONE + r) ** n


def fv(r: Decimal, n: int, pmt: Decimal, pv: Decimal = ZERO, when: int = 0) -> Decimal:
    """Excel sign convention: money paid out is negative."""
    with localcontext() as c:
        c.prec = PREC
        if r == 0:
            return -(pv + pmt * n)
        g = _growth(r, n)
        return -(pv * g + pmt * (ONE + r * when) * (g - 1) / r)


def pmt(r: Decimal, n: int, pv: Decimal, fv_: Decimal = ZERO, when: int = 0) -> Decimal:
    if n < 1:
        raise ValueError("periods must be at least 1")
    with localcontext() as c:
        c.prec = PREC
        if r == 0:
            return -(pv + fv_) / n
        g = _growth(r, n)
        return -(r * (pv * g + fv_)) / ((ONE + r * when) * (g - 1))


def npv(r: Decimal, flows: list[Decimal], first_at_zero: bool = False) -> Decimal:
    """Excel's NPV discounts the first flow by one period; first_at_zero=True leaves the first flow undiscounted."""
    with localcontext() as c:
        c.prec = PREC
        total = ZERO
        base = ONE + r
        if base == 0:
            raise ValueError("rate must not be -100%")
        for i, f in enumerate(flows):
            total += f / base ** (i if first_at_zero else i + 1)
        return total


def irr(flows: list[Decimal], guess: float = 0.1) -> float:
    """The rate that makes the NPV zero (first flow at time 0). Of several roots, the one nearest the guess.
    Raises ValueError when there is no sign change in the flows or no root between -99.99% and 1,000,000%."""
    if not (any(f > 0 for f in flows) and any(f < 0 for f in flows)):
        raise ValueError("cash flows need at least one positive and one negative value")
    fl = [float(f) for f in flows]

    def f(r: float) -> float:
        return sum(c / (1 + r) ** i for i, c in enumerate(fl))

    lo, hi = -0.9999, 10000.0
    grid = {x / 1000 for x in range(-999, 10001, 5)} | {10.0 * 1.05 ** k for k in range(0, 190)}
    pts = sorted({lo, hi} | {x for x in grid if x <= hi})
    brackets = []
    prev_r, prev_v = pts[0], f(pts[0])
    for r in pts[1:]:
        try:
            v = f(r)
        except (OverflowError, ZeroDivisionError):
            continue
        if prev_v == 0:
            brackets.append((prev_r, prev_r))
        elif prev_v * v < 0:
            brackets.append((prev_r, r))
        prev_r, prev_v = r, v
    if prev_v == 0:
        brackets.append((prev_r, prev_r))
    if not brackets:
        raise ValueError("no rate between -99.99% and 1,000,000% makes the NPV zero")
    roots = []
    for a, b in brackets:
        if a == b:
            roots.append(a)
            continue
        fa = f(a)
        for _ in range(200):
            m = (a + b) / 2
            fm = f(m)
            if fm == 0 or (b - a) < 1e-15:
                break
            if fa * fm < 0:
                b = m
            else:
                a, fa = m, fm
        roots.append((a + b) / 2)
    return min(roots, key=lambda x: abs(x - guess))


def allocate(amount: Decimal, weights: list[Decimal], decimals: int = 2) -> list[Decimal]:
    """Split an amount in proportion to the weights so that the parts add up to the amount exactly.
    Largest-remainder method; ties go to the earlier weight. Negative amounts are split by magnitude."""
    if not weights or any(w < 0 for w in weights) or sum(weights) == 0:
        raise ValueError("weights must be non-negative and not all zero")
    unit = Decimal(1).scaleb(-decimals)
    sign = -1 if amount < 0 else 1
    total_units = int((abs(q(amount, decimals)) / unit).to_integral_value())
    with localcontext() as c:
        c.prec = PREC
        wsum = sum(weights)
        exact = [Decimal(total_units) * w / wsum for w in weights]
    floors = [int(e.to_integral_value(rounding=ROUND_FLOOR)) for e in exact]
    left = total_units - sum(floors)
    order = sorted(range(len(weights)), key=lambda i: (-(exact[i] - floors[i]), i))
    for i in order[:left]:
        floors[i] += 1
    return [sign * Decimal(u) * unit for u in floors]


def vat(amount: Decimal, rate_pct: Decimal, mode: str = "net", decimals: int = 2) -> dict[str, Decimal]:
    """mode 'net': amount is without VAT. mode 'gross': amount includes VAT. VAT is rounded half away from zero; the other side follows."""
    if rate_pct <= -100:
        raise ValueError("rate must be above -100%")
    with localcontext() as c:
        c.prec = PREC
        if mode == "net":
            net = q(amount, decimals)
            tax = q(net * rate_pct / 100, decimals)
            return {"net": net, "vat": tax, "gross": net + tax}
        if mode == "gross":
            gross = q(amount, decimals)
            tax = q(gross * rate_pct / (100 + rate_pct), decimals)
            return {"net": gross - tax, "vat": tax, "gross": gross}
    raise ValueError("mode must be 'net' or 'gross'")


def loan(principal: Decimal, annual_pct: Decimal, n: int, per_year: int = 12, payment: Decimal | None = None) -> dict:
    """Level-payment loan in cents. The payment is rounded; each period's interest is rounded; the last payment clears the balance."""
    if n < 1 or n > MAX_PERIODS:
        raise ValueError(f"periods must be between 1 and {MAX_PERIODS}")
    if principal <= 0:
        raise ValueError("principal must be positive")
    r = periodic_rate(annual_pct, per_year)
    pay = q(payment, 2) if payment is not None else q(-pmt(r, n, principal), 2)
    if pay <= 0:
        raise ValueError("payment must be positive")
    balance = q(principal, 2)
    rows = []
    for k in range(1, n + 1):
        with localcontext() as c:
            c.prec = PREC
            interest = q(balance * r, 2)
        if k == n or pay - interest >= balance:
            principal_part = balance  # last period, or a payment large enough to finish early
        else:
            principal_part = pay - interest
        paid = principal_part + interest
        balance -= principal_part
        rows.append((k, paid, interest, principal_part, balance))
        if balance == 0:
            break
    return {
        "payment": pay,
        "periods": len(rows),
        "total_paid": sum((x[1] for x in rows), ZERO),
        "total_interest": sum((x[2] for x in rows), ZERO),
        "last_payment": rows[-1][1],
        "rows": rows,
    }


def is_finite_number(x: float) -> bool:
    return not (math.isnan(x) or math.isinf(x))
