from datetime import date

import pytest

from bondpricer.daycount import DayCount, days_30_360_us, days_30e_360, year_fraction

D = date


# Reference cases from the SIA 30/360 US rules (ISDA 2006 4.16 examples + Feb rule).
@pytest.mark.parametrize("d1, d2, expected", [
    (D(2007, 1, 15), D(2007, 1, 30), 15),
    (D(2007, 1, 15), D(2007, 2, 15), 30),
    (D(2007, 1, 15), D(2007, 7, 15), 180),
    (D(2007, 9, 30), D(2008, 3, 31), 180),
    (D(2007, 9, 30), D(2007, 10, 31), 30),
    (D(2007, 2, 28), D(2007, 3, 31), 30),    # last-of-Feb start rolls to 30
    (D(2008, 2, 29), D(2009, 2, 28), 360),   # last-of-Feb both ends
    (D(2007, 8, 31), D(2008, 2, 29), 179),
])
def test_30_360_us(d1, d2, expected):
    assert days_30_360_us(d1, d2) == expected


@pytest.mark.parametrize("d1, d2, expected", [
    (D(2007, 2, 28), D(2007, 3, 31), 32),    # 30E/360 does NOT apply the Feb rule
    (D(2007, 8, 31), D(2008, 2, 29), 179),
    (D(2007, 1, 31), D(2007, 3, 31), 60),
])
def test_30e_360(d1, d2, expected):
    assert days_30e_360(d1, d2) == expected


def test_act_act_isda_spans_leap_year():
    yf = year_fraction(DayCount.ACT_ACT_ISDA, D(2003, 11, 1), D(2004, 5, 1))
    assert yf == pytest.approx(61 / 365 + 121 / 366, abs=1e-15)


def test_act_act_icma_regular_period_is_exactly_one_over_freq():
    s, e = D(1999, 11, 1), D(2000, 5, 1)
    assert year_fraction(DayCount.ACT_ACT_ICMA, s, e, s, e, 2) == 0.5


def test_act_act_icma_requires_reference_period():
    with pytest.raises(ValueError):
        year_fraction(DayCount.ACT_ACT_ICMA, D(2020, 1, 1), D(2020, 6, 1))


def test_simple_actual_conventions():
    s, e = D(2024, 1, 1), D(2025, 1, 1)   # 366 days
    assert year_fraction(DayCount.ACT_360, s, e) == 366 / 360
    assert year_fraction(DayCount.ACT_365F, s, e) == 366 / 365
    assert year_fraction(DayCount.ACT_ACT_ISDA, s, e) == 1.0


@pytest.mark.parametrize("dc", [d for d in DayCount if d is not DayCount.ACT_ACT_ICMA])
def test_antisymmetric(dc):
    a, b = D(2021, 3, 31), D(2023, 8, 17)
    assert year_fraction(dc, a, b) == -year_fraction(dc, b, a)
