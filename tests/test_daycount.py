import datetime as dt
from fractions import Fraction

import pytest

from finance_mcp.daycount import day_count, days_30_360_us, days_30e_360
from finance_mcp.server import call_tool

D = dt.date


@pytest.mark.parametrize("a, b, us, eu", [
    (D(2026, 1, 31), D(2026, 3, 31), 60, 60),
    (D(2026, 1, 30), D(2026, 3, 31), 60, 60),
    (D(2026, 1, 15), D(2026, 3, 31), 76, 75),     # US keeps the 31st when the start is before the 30th
    (D(2026, 2, 28), D(2026, 3, 31), 31, 32),     # end of February counts as the 30th (US)
    (D(2028, 2, 29), D(2029, 2, 28), 360, 359),   # both end of February
    (D(2026, 3, 1), D(2026, 3, 1), 0, 0),
])
def test_thirty_360_variants(a, b, us, eu):
    assert days_30_360_us(a, b) == us
    assert days_30e_360(a, b) == eu


def test_actual_conventions():
    a, b = D(2026, 1, 1), D(2026, 7, 1)  # 181 days
    assert day_count(a, b, "actual/360") == (181, Fraction(181, 360))
    assert day_count(a, b, "actual/365") == (181, Fraction(181, 365))
    assert day_count(a, b, "actual/actual") == (181, Fraction(181, 365))
    assert day_count(D(2028, 1, 1), D(2028, 7, 1), "actual/actual") == (182, Fraction(182, 366))


def test_actual_actual_over_a_year_uses_average_year_length():
    a, b = D(2027, 6, 1), D(2029, 6, 1)  # spans 2027, 2028 (leap), 2029
    days = (b - a).days
    assert day_count(a, b, "actual/actual")[1] == Fraction(days) / Fraction(365 + 366 + 365, 3)


def test_actual_actual_within_a_year_across_feb29():
    assert day_count(D(2027, 12, 1), D(2028, 3, 1), "actual/actual")[1] == Fraction(91, 366)
    assert day_count(D(2028, 3, 1), D(2029, 2, 1), "actual/actual")[1] == Fraction(337, 365)


def test_dates_in_either_order_and_bad_convention():
    assert day_count(D(2026, 7, 1), D(2026, 1, 1), "30/360") == day_count(D(2026, 1, 1), D(2026, 7, 1), "30/360")
    with pytest.raises(ValueError):
        day_count(D(2026, 1, 1), D(2026, 2, 1), "act/act")


def tool(name, args):
    r = call_tool(name, args)
    return r["structuredContent"] if not r["isError"] else r["content"][0]["text"]


def test_accrued_interest_tool():
    r = tool("accrued_interest", {"principal": "10000", "annual_rate_pct": 5, "start_date": "2026-01-31",
                                  "end_date": "2026-07-31", "convention": "30/360"})
    assert r["interest"] == "250.00" and r["days"] == 180 and r["year_fraction"] == "0.500000000000000"
    r = tool("accrued_interest", {"principal": 1000000, "annual_rate_pct": "3.5", "start_date": "2026-03-01",
                                  "end_date": "2026-04-15", "convention": "actual/360"})
    assert r["days"] == 45 and r["interest"] == "4375.00"
    r = tool("accrued_interest", {"principal": 1234.56, "annual_rate_pct": 7, "start_date": "2026-01-01",
                                  "end_date": "2026-01-02"})  # default actual/365
    assert r["convention"] == "actual/365" and r["interest"] == "0.24" and r["unrounded_interest"] == "0.2367649315"


def test_day_count_tool():
    r = tool("day_count", {"start_date": "2028-02-29", "end_date": "2029-02-28", "convention": "30E/360"})
    assert r["days"] == 359 and r["actual_days"] == 365 and r["yearfrac_basis"] == 4


@pytest.mark.parametrize("args, msg", [
    ({"start_date": "2026-1-5", "end_date": "2026-02-01"}, "YYYY-MM-DD"),
    ({"start_date": "2026-02-30", "end_date": "2026-03-01"}, "YYYY-MM-DD"),
    ({"start_date": "2026-01-01"}, "missing argument: end_date"),
    ({"start_date": "2026-01-01", "end_date": "2026-02-01", "convention": "ACT/ACT"}, "convention must be"),
    ({"start_date": "1800-01-01", "end_date": "2026-02-01"}, "1900"),
])
def test_day_count_tool_errors(args, msg):
    assert msg in tool("day_count", args)


def test_accrued_interest_rejects_reversed_dates():
    assert "before" in tool("accrued_interest", {"principal": 1, "annual_rate_pct": 1, "start_date": "2026-02-01",
                                                 "end_date": "2026-01-01"})
