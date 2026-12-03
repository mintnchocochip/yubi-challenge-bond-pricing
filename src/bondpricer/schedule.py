"""Coupon schedule generation and business-day adjustment.

Schedules are rolled backward from maturity (the market convention), each date
computed directly from maturity rather than chained, so day-of-month clamping
never drifts (Aug-31 -> Feb-28 -> Aug-28 is the bug chaining causes).
Accrual uses unadjusted dates; only payment dates are business-day adjusted.
"""
import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from enum import Enum


class BDC(str, Enum):
    UNADJUSTED = "UNADJUSTED"
    FOLLOWING = "FOLLOWING"
    MODIFIED_FOLLOWING = "MODIFIED_FOLLOWING"
    PRECEDING = "PRECEDING"


def is_business_day(d: date, holidays: frozenset[date] = frozenset()) -> bool:
    return d.weekday() < 5 and d not in holidays


def adjust(d: date, bdc: BDC, holidays: frozenset[date] = frozenset()) -> date:
    if bdc is BDC.UNADJUSTED:
        return d
    step = -1 if bdc is BDC.PRECEDING else 1
    out = d
    while not is_business_day(out, holidays):
        out += timedelta(days=step)
    if bdc is BDC.MODIFIED_FOLLOWING and out.month != d.month:
        return adjust(d, BDC.PRECEDING, holidays)
    return out


_DIM = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def _days_in_month(y: int, m: int) -> int:
    # calendar.monthrange also computes the weekday; this is ~10x faster on the hot path.
    return 29 if m == 2 and calendar.isleap(y) else _DIM[m - 1]


def _is_month_end(d: date) -> bool:
    return d.day == _days_in_month(d.year, d.month)


def add_months(d: date, n: int, eom: bool = False) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    last = _days_in_month(y, m)
    day = last if (eom and _is_month_end(d)) else min(d.day, last)
    return date(y, m, day)


@dataclass(frozen=True, slots=True)
class Period:
    accrual_start: date
    accrual_end: date
    ref_start: date      # notional regular period, differs from accrual_start on a stub
    ref_end: date
    payment_date: date

    @property
    def is_stub(self) -> bool:
        return self.accrual_start != self.ref_start


def generate(
    issue: date, maturity: date, freq: int, eom: bool = True,
    bdc: BDC = BDC.FOLLOWING, holidays: frozenset[date] = frozenset(),
) -> list[Period]:
    if freq not in (1, 2, 4, 12):
        raise ValueError(f"frequency must be 1, 2, 4 or 12, got {freq}")
    if maturity <= issue:
        raise ValueError("maturity must be after issue date")
    step = 12 // freq
    # Roll back from maturity until we pass issue; the last date is the notional
    # start of the first period (== issue when there is no stub).
    rolls = [maturity]
    k = 1
    while rolls[-1] > issue:
        rolls.append(add_months(maturity, -k * step, eom))
        k += 1
    rolls.reverse()
    return [
        Period(issue if i == 0 else ref_start, end, ref_start, end, adjust(end, bdc, holidays))
        for i, (ref_start, end) in enumerate(zip(rolls, rolls[1:]))
    ]
