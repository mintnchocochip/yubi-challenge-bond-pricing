"""Exact numerical parity against QuantLib, an independent reference implementation.

Scope: ACT/ACT ICMA everywhere (stubs included). 30/360 on dates that are not
month ends: there QuantLib measures discount time as a running sum of 30/360
fractions, while we use the SIA formula w = DSC/E with E = 360/f fixed. The two
agree except when a 31st/month-end date shrinks a 30/360 interval (see
SUBMISSION.md, "Convention divergences").
"""
from datetime import date, timedelta

import pytest
from hypothesis import given, settings, strategies as st

from bondpricer import BDC, Bond, DayCount, accrued_interest, clean_from_yield

ql = pytest.importorskip("QuantLib")

QL_DC = {
    DayCount.ACT_ACT_ICMA: lambda: ql.ActualActual(ql.ActualActual.ISMA),
    DayCount.THIRTY_360_US: lambda: ql.Thirty360(ql.Thirty360.USA),
}
QL_FREQ = {1: ql.Annual, 2: ql.Semiannual, 4: ql.Quarterly, 12: ql.Monthly}


def qd(d: date):
    return ql.Date(d.day, d.month, d.year)


def ql_prices(bond: Bond, settle: date, y: float):
    ql.Settings.instance().evaluationDate = qd(settle)
    sch = ql.Schedule(qd(bond.issue), qd(bond.maturity), ql.Period(QL_FREQ[bond.freq]),
                      ql.NullCalendar(), ql.Unadjusted, ql.Unadjusted,
                      ql.DateGeneration.Backward, bond.eom)
    dc = QL_DC[bond.day_count]()
    qb = ql.FixedRateBond(0, 100.0, sch, [bond.coupon], dc)
    clean = ql.BondFunctions.cleanPrice(qb, y, dc, ql.Compounded, QL_FREQ[bond.freq], qd(settle))
    return clean, ql.BondFunctions.accruedAmount(qb, qd(settle))


@settings(deadline=None, max_examples=300)
@given(
    dc=st.sampled_from([DayCount.ACT_ACT_ICMA, DayCount.THIRTY_360_US]),
    issue=st.dates(date(2001, 1, 1), date(2035, 1, 1)),
    tenor_days=st.integers(200, 30 * 365),
    freq=st.sampled_from([1, 2, 4]),
    coupon=st.floats(0.0, 0.15),
    y=st.floats(-0.005, 0.20),
    settle_frac=st.floats(0, 0.999),
)
def test_parity_with_quantlib(dc, issue, tenor_days, freq, coupon, y, settle_frac):
    maturity = issue + timedelta(days=tenor_days)
    if dc is DayCount.THIRTY_360_US:     # stay off month ends, see module docstring
        maturity = maturity.replace(day=min(maturity.day, 27))
        issue = issue.replace(day=min(issue.day, 27))
    bond = Bond(issue, maturity, coupon, freq, dc, eom=True, bdc=BDC.UNADJUSTED)
    settle = issue + timedelta(days=int(settle_frac * (maturity - issue).days))
    if dc is DayCount.THIRTY_360_US:
        settle = settle.replace(day=min(settle.day, 27))
    if settle >= maturity:
        return
    q_clean, q_acc = ql_prices(bond, settle, y)
    assert accrued_interest(bond, settle) == pytest.approx(q_acc, abs=1e-10)
    assert clean_from_yield(bond, settle, y) == pytest.approx(q_clean, abs=1e-9)
