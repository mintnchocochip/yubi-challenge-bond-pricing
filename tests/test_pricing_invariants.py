"""Property-based invariants. Hypothesis generates thousands of random term
sheets, so nothing here is tuned to a fixed sample."""
from datetime import date, timedelta

import numpy as np
import pytest
from hypothesis import assume, given, settings, strategies as st

from bondpricer import (
    Bond, DayCount, accrued_interest, analytics, clean_from_yield,
    dirty_from_yield, yield_from_clean,
)
from bondpricer.batch import Book
from bondpricer.pricing import _current_period

D = date


@st.composite
def bond_and_settle(draw, day_counts=tuple(DayCount), max_day=31):
    issue = draw(st.dates(D(2000, 1, 1), D(2040, 1, 1)))
    if issue.day > max_day:
        issue = issue.replace(day=max_day)
    years = draw(st.integers(1, 30))
    maturity = issue.replace(year=issue.year + years) if not (issue.month == 2 and issue.day == 29) \
        else D(issue.year + years, 2, 28)
    bond = Bond(
        issue=issue, maturity=maturity,
        coupon=draw(st.sampled_from([0.0, 0.0125, 0.05, 0.0725, 0.15])),
        freq=draw(st.sampled_from([1, 2, 4, 12])),
        day_count=draw(st.sampled_from(day_counts)),
        eom=draw(st.booleans()),
    )
    settle = issue + timedelta(days=draw(st.integers(0, (maturity - issue).days - 1)))
    return bond, settle


yields = st.floats(-0.01, 0.25, allow_nan=False)


@given(bond_and_settle(), yields)
def test_price_yield_round_trip(bs, y):
    bond, settle = bs
    clean = clean_from_yield(bond, settle, y)
    y2 = yield_from_clean(bond, settle, clean)
    assert clean_from_yield(bond, settle, y2) == pytest.approx(clean, abs=1e-9)
    if analytics(bond, settle, y).modified_duration > 0.05:
        assert y2 == pytest.approx(y, abs=1e-9)


@given(bond_and_settle(), yields)
def test_price_strictly_decreasing_in_yield(bs, y):
    bond, settle = bs
    assert dirty_from_yield(bond, settle, y) > dirty_from_yield(bond, settle, y + 1e-4)


@given(bond_and_settle(day_counts=(DayCount.ACT_ACT_ICMA, DayCount.THIRTY_360_US, DayCount.THIRTY_E_360), max_day=28))
def test_par_bond_prices_at_100_on_coupon_dates(bs):
    bond, _ = bs
    regular = [p for p in bond.schedule if not p.is_stub][1:]
    assume(regular)
    for p in regular[:3]:
        assert clean_from_yield(bond, p.accrual_start, bond.coupon) == pytest.approx(100, abs=1e-9)


@given(bond_and_settle(day_counts=(DayCount.ACT_ACT_ICMA,)))
def test_par_bond_clean_at_most_100_between_coupons(bs):
    """(1+x)^a <= 1 + a*x for a in [0,1]: compounding accrual is below simple
    accrual, so between coupon dates a par-yield bond's clean price dips under par."""
    bond, settle = bs
    assume(not bond.schedule[_current_period(bond, settle)].is_stub)
    assert clean_from_yield(bond, settle, bond.coupon) <= 100 + 1e-9


@given(bond_and_settle())
def test_accrued_bounds(bs):
    bond, settle = bs
    p = bond.schedule[_current_period(bond, settle)]
    acc = accrued_interest(bond, settle)
    assert accrued_interest(bond, p.accrual_start) == 0
    assert 0 <= acc <= bond.coupon_amount(p) + 1e-12


@settings(deadline=None)
@given(bond_and_settle(), st.floats(0.0, 0.2))
def test_risk_measures_match_finite_differences(bs, y):
    bond, settle = bs
    a = analytics(bond, settle, y)
    h = 1e-6
    up, dn = dirty_from_yield(bond, settle, y + h), dirty_from_yield(bond, settle, y - h)
    assert a.modified_duration == pytest.approx(-(up - dn) / (2 * h * a.dirty), rel=1e-5, abs=1e-7)
    h = 1e-4
    up, dn = dirty_from_yield(bond, settle, y + h), dirty_from_yield(bond, settle, y - h)
    assert a.convexity == pytest.approx((up - 2 * a.dirty + dn) / (h * h * a.dirty), rel=1e-4, abs=1e-4)
    assert a.dv01 == pytest.approx(a.modified_duration * a.dirty * 1e-4, rel=1e-12)
    assert a.clean == pytest.approx(a.dirty - a.accrued, abs=1e-12)


def test_zero_coupon_closed_form():
    b = Bond(D(2020, 1, 15), D(2030, 1, 15), 0.0, 2, DayCount.ACT_ACT_ICMA)
    assert clean_from_yield(b, D(2020, 1, 15), 0.04) == pytest.approx(100 / 1.02 ** 20, abs=1e-12)


@settings(deadline=None, max_examples=25)
@given(st.lists(bond_and_settle(), min_size=1, max_size=40), st.data())
def test_vectorized_book_matches_scalar(items, data):
    settle = max(s for _, s in items)
    bonds = [b for b, _ in items if b.maturity > settle]
    assume(bonds)
    ys = np.array([data.draw(yields) for _ in bonds])
    book = Book(bonds, settle)
    scalar = [clean_from_yield(b, settle, y) for b, y in zip(bonds, ys)]
    np.testing.assert_allclose(book.clean(ys), scalar, rtol=0, atol=1e-9)


@pytest.mark.parametrize("settle", [D(2019, 12, 31), D(2030, 1, 15), D(2031, 1, 1)])
def test_rejects_settlement_outside_life(settle):
    b = Bond(D(2020, 1, 15), D(2030, 1, 15), 0.05)
    with pytest.raises(ValueError):
        clean_from_yield(b, settle, 0.05)


@pytest.mark.parametrize("price", [0.0, -5.0, float("nan"), float("inf"), 1e9])
def test_rejects_impossible_prices(price):
    b = Bond(D(2020, 1, 15), D(2030, 1, 15), 0.05)
    with pytest.raises(ValueError):
        yield_from_clean(b, D(2024, 3, 1), price)


@pytest.mark.parametrize("coupon", [-0.01, 1.0, 5.0])
def test_rejects_invalid_coupon(coupon):
    with pytest.raises(ValueError):
        Bond(D(2020, 1, 15), D(2030, 1, 15), coupon)
