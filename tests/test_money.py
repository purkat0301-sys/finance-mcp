from decimal import Decimal as D

import pytest

from finance_mcp import money


def test_pmt_textbook_loan():
    r = money.periodic_rate(D(6), 12)
    assert money.q(-money.pmt(r, 12, D(10000)), 2) == D("860.66")
    assert money.q(-money.pmt(r, 360, D(200000)), 2) == D("1199.10")


def test_pmt_zero_rate_and_begin_of_period():
    assert -money.pmt(D(0), 10, D(1000)) == D(100)
    r = money.periodic_rate(D(12), 12)
    end = -money.pmt(r, 12, D(1000), D(0), 0)
    begin = -money.pmt(r, 12, D(1000), D(0), 1)
    assert begin == pytest.approx(end / (1 + r), rel=D("1e-12"))


def test_pmt_rejects_zero_periods():
    with pytest.raises(ValueError):
        money.pmt(D("0.01"), 0, D(100))


def test_fv_and_zero_rate():
    assert money.fv(D(0), 12, D(-100), D(0)) == D(1200)
    assert money.q(money.fv(D("0.01"), 12, D(-100), D(0)), 2) == D("1268.25")


def test_npv_conventions():
    flows = [D(100), D(100), D(100)]
    assert money.q(money.npv(D("0.1"), flows), 2) == D("248.69")
    assert money.q(money.npv(D("0.1"), flows, first_at_zero=True), 2) == D("273.55")


def test_npv_minus_100_percent():
    with pytest.raises(ValueError):
        money.npv(D(-1), [D(1)])


def test_irr_simple():
    assert money.irr([D(-100), D(110)]) == pytest.approx(0.10, abs=1e-9)
    assert money.irr([D(-1000), D(300), D(420), D(680)]) == pytest.approx(0.1634056, abs=1e-7)


def test_irr_negative_and_huge_rates():
    assert money.irr([D(-100), D(50)]) == pytest.approx(-0.5, abs=1e-9)
    assert money.irr([D(-1), D(100)]) == pytest.approx(99.0, abs=1e-6)


def test_irr_needs_both_signs():
    with pytest.raises(ValueError):
        money.irr([D(1), D(2)])
    with pytest.raises(ValueError):
        money.irr([D(-100), D(0), D(0)])


def test_irr_picks_the_root_nearest_the_guess():
    flows = [D(-100), D(230), D(-132)]  # roots at 10% and 20%
    assert money.irr(flows, 0.0) == pytest.approx(0.10, abs=1e-6)
    assert money.irr(flows, 0.3) == pytest.approx(0.20, abs=1e-6)


def test_allocate_thirds_and_conservation():
    assert money.allocate(D("100.00"), [D(1), D(1), D(1)]) == [D("33.34"), D("33.33"), D("33.33")]
    parts = money.allocate(D("0.05"), [D(1)] * 7)
    assert sum(parts) == D("0.05") and set(parts) <= {D("0.00"), D("0.01")}


def test_allocate_proportional_and_zero_weight():
    assert money.allocate(D("10.00"), [D(3), D(0), D(1)]) == [D("7.50"), D("0.00"), D("2.50")]


def test_allocate_negative_amount_mirrors_positive():
    pos = money.allocate(D("100.01"), [D(2), D(3), D(5)])
    neg = money.allocate(D("-100.01"), [D(2), D(3), D(5)])
    assert neg == [-p for p in pos]


def test_allocate_other_decimals():
    assert sum(money.allocate(D("1"), [D(1)] * 3, 0)) == D(1)
    assert sum(money.allocate(D("1.234"), [D(1)] * 3, 3)) == D("1.234")


@pytest.mark.parametrize("w", [[], [D(0), D(0)], [D(-1), D(2)]])
def test_allocate_bad_weights(w):
    with pytest.raises(ValueError):
        money.allocate(D(1), w)


def test_vat_net_and_gross_round_half_away_from_zero():
    assert money.vat(D("100"), D(19), "net") == {"net": D("100.00"), "vat": D("19.00"), "gross": D("119.00")}
    assert money.vat(D("119"), D(19), "gross") == {"net": D("100.00"), "vat": D("19.00"), "gross": D("119.00")}
    assert money.vat(D("0.50"), D(1), "net")["vat"] == D("0.01")      # 0.005 -> 0.01
    assert money.vat(D("-0.50"), D(1), "net")["vat"] == D("-0.01")    # symmetric for credit notes


def test_vat_gross_parts_add_up():
    for cents in range(1, 3000):
        v = money.vat(D(cents) / 100, D("7"), "gross")
        assert v["net"] + v["vat"] == v["gross"]


def test_vat_bad_inputs():
    with pytest.raises(ValueError):
        money.vat(D(1), D(-100))
    with pytest.raises(ValueError):
        money.vat(D(1), D(10), "x")


def test_loan_totals_are_consistent():
    r = money.loan(D(10000), D(6), 12)
    assert r["payment"] == D("860.66") and r["last_payment"] == D("860.70")
    assert r["rows"][-1][4] == 0
    assert r["total_paid"] == sum(x[1] for x in r["rows"]) and r["total_paid"] - r["total_interest"] == D(10000)


def test_loan_zero_rate():
    r = money.loan(D(1000), D(0), 3)
    assert [x[1] for x in r["rows"]] == [D("333.33"), D("333.33"), D("333.34")] and r["total_interest"] == 0


def test_loan_fixed_payment_can_finish_early():
    r = money.loan(D(1000), D(0), 12, payment=D(400))
    assert r["periods"] == 3 and r["last_payment"] == D(200)


def test_loan_limits():
    with pytest.raises(ValueError):
        money.loan(D(1000), D(5), money.MAX_PERIODS + 1)
    with pytest.raises(ValueError):
        money.loan(D(0), D(5), 12)
