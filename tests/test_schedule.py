from datetime import date, timedelta

import pytest
from hypothesis import given, strategies as st

from bondpricer.schedule import BDC, add_months, adjust, generate

D = date


def test_eom_rolls_stay_on_month_end():
    ps = generate(D(2020, 8, 31), D(2025, 8, 31), 2, eom=True)
    assert [p.accrual_end for p in ps[:3]] == [D(2021, 2, 28), D(2021, 8, 31), D(2022, 2, 28)]
    assert ps[7].accrual_end == D(2024, 8, 31)
    assert ps[6].accrual_end == D(2024, 2, 29)   # leap year month end


def test_no_day_drift_without_eom():
    # Chained rolling would give Aug-31 -> Feb-28 -> Aug-28. Rolling from maturity must not.
    ps = generate(D(2020, 8, 31), D(2025, 8, 31), 2, eom=False)
    assert all(p.accrual_end.day in (28, 29, 31) for p in ps)
    assert ps[-2].accrual_end == D(2025, 2, 28) and ps[-1].accrual_end == D(2025, 8, 31)


def test_short_front_stub():
    ps = generate(D(2021, 5, 3), D(2031, 8, 31), 2)
    assert ps[0].is_stub
    assert ps[0].accrual_start == D(2021, 5, 3)
    assert ps[0].ref_start == D(2021, 2, 28) and ps[0].ref_end == D(2021, 8, 31)
    assert not any(p.is_stub for p in ps[1:])


def test_modified_following_does_not_cross_month():
    sat = D(2024, 8, 31)
    assert adjust(sat, BDC.FOLLOWING) == D(2024, 9, 2)
    assert adjust(sat, BDC.MODIFIED_FOLLOWING) == D(2024, 8, 30)
    assert adjust(sat, BDC.PRECEDING) == D(2024, 8, 30)


def test_holidays_respected():
    hol = frozenset({D(2024, 9, 2)})
    assert adjust(D(2024, 8, 31), BDC.FOLLOWING, hol) == D(2024, 9, 3)


@pytest.mark.parametrize("bad", [
    dict(issue=D(2025, 1, 1), maturity=D(2024, 1, 1), freq=2),
    dict(issue=D(2024, 1, 1), maturity=D(2025, 1, 1), freq=3),
])
def test_rejects_invalid_term_sheet(bad):
    with pytest.raises(ValueError):
        generate(**bad)


@given(
    issue=st.dates(D(2000, 1, 1), D(2040, 1, 1)),
    tenor_days=st.integers(1, 50 * 365),
    freq=st.sampled_from([1, 2, 4, 12]),
    eom=st.booleans(),
)
def test_schedule_partitions_issue_to_maturity(issue, tenor_days, freq, eom):
    """Invariant: periods tile [issue, maturity] with no gap, overlap or empty period."""
    maturity = issue + timedelta(days=tenor_days)
    ps = generate(issue, maturity, freq, eom)
    assert ps[0].accrual_start == issue and ps[-1].accrual_end == maturity
    for a, b in zip(ps, ps[1:]):
        assert a.accrual_end == b.accrual_start
    for p in ps:
        assert p.accrual_start < p.accrual_end
        assert p.ref_start <= p.accrual_start          # only short stubs
        assert p.payment_date.weekday() < 5
    assert sum(p.is_stub for p in ps) <= 1 and not any(p.is_stub for p in ps[1:])


@given(st.dates(D(1990, 1, 1), D(2090, 1, 1)), st.integers(-600, 600))
def test_add_months_valid_and_clamped(d, n):
    r = add_months(d, n)
    assert r.day <= d.day
    assert (r.year * 12 + r.month) - (d.year * 12 + d.month) == n
