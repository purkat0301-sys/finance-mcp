"""Day-count conventions for interest between two dates.

Conventions and the spreadsheet YEARFRAC basis they correspond to:

  30/360      basis 0  US (NASD) 30/360 with the end-of-February rules used by YEARFRAC
  actual/actual basis 1  actual days / days in the year (average year length for spans over a year)
  actual/360  basis 2
  actual/365  basis 3  (actual/365 fixed)
  30E/360     basis 4  European 30/360

The result is exact: a Fraction, so callers can round once at the end.
"""

from __future__ import annotations

import calendar
import datetime as dt
from fractions import Fraction

CONVENTIONS = {"30/360": 0, "actual/actual": 1, "actual/360": 2, "actual/365": 3, "30E/360": 4}


def _last_of_feb(d: dt.date) -> bool:
    return d.month == 2 and d.day == calendar.monthrange(d.year, 2)[1]


def days_30_360_us(a: dt.date, b: dt.date) -> int:
    """US 30/360 as YEARFRAC basis 0 applies it: the first matching rule wins."""
    d1, d2 = a.day, b.day
    if d1 == 31 and d2 == 31:
        d1 = d2 = 30
    elif d1 == 31:
        d1 = 30
    elif d1 == 30 and d2 == 31:
        d2 = 30
    elif _last_of_feb(a) and _last_of_feb(b):
        d1 = d2 = 30
    elif _last_of_feb(a):
        d1 = 30
    return 360 * (b.year - a.year) + 30 * (b.month - a.month) + (d2 - d1)


def days_30e_360(a: dt.date, b: dt.date) -> int:
    d1, d2 = min(a.day, 30), min(b.day, 30)
    return 360 * (b.year - a.year) + 30 * (b.month - a.month) + (d2 - d1)


def _feb29_between(a: dt.date, b: dt.date) -> bool:
    """A 29 February in [a, b] (both inclusive)."""
    for y in range(a.year, b.year + 1):
        if calendar.isleap(y) and a <= dt.date(y, 2, 29) <= b:
            return True
    return False


def _actual_actual(a: dt.date, b: dt.date) -> Fraction:
    days = (b - a).days
    if days == 0:
        return Fraction(0)
    within_year = a.year == b.year or (b.year == a.year + 1 and (a.month, a.day) >= (b.month, b.day))
    if within_year:
        if a.year == b.year:
            year_len = 366 if calendar.isleap(a.year) else 365
        else:
            year_len = 366 if _feb29_between(a, b) else 365
        return Fraction(days, year_len)
    years = b.year - a.year + 1
    total = sum(366 if calendar.isleap(y) else 365 for y in range(a.year, b.year + 1))
    return Fraction(days) / Fraction(total, years)


def day_count(start: dt.date, end: dt.date, convention: str) -> tuple[int, Fraction]:
    """Return (days counted under the convention, year fraction). Dates may come in either order;
    like YEARFRAC, the result is for the span between them and never negative."""
    if convention not in CONVENTIONS:
        raise ValueError(f"convention must be one of {', '.join(CONVENTIONS)}")
    a, b = (start, end) if start <= end else (end, start)
    if convention == "30/360":
        n = days_30_360_us(a, b)
        return n, Fraction(n, 360)
    if convention == "30E/360":
        n = days_30e_360(a, b)
        return n, Fraction(n, 360)
    n = (b - a).days
    if convention == "actual/360":
        return n, Fraction(n, 360)
    if convention == "actual/365":
        return n, Fraction(n, 365)
    return n, _actual_actual(a, b)
