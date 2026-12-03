"""Day-count conventions.

Every function returns a year fraction between d1 and d2. ICMA needs the
reference coupon period (ref_start, ref_end) and the coupon frequency, so all
conventions share one signature and the caller never branches on convention.
"""
from datetime import date, timedelta
from enum import Enum


class DayCount(str, Enum):
    THIRTY_360_US = "30/360"        # 30/360 US (SIA), incl. last-of-Feb rule
    THIRTY_E_360 = "30E/360"        # Eurobond Basis
    ACT_360 = "ACT/360"
    ACT_365F = "ACT/365F"
    ACT_ACT_ISDA = "ACT/ACT ISDA"
    ACT_ACT_ICMA = "ACT/ACT ICMA"


def _is_last_of_feb(d: date) -> bool:
    return d.month == 2 and (d + timedelta(days=1)).month == 3


def days_30_360_us(d1: date, d2: date) -> int:
    y1, m1, dd1 = d1.year, d1.month, d1.day
    y2, m2, dd2 = d2.year, d2.month, d2.day
    # SIA Standard Securities Calculation Methods rules, applied in this order.
    if _is_last_of_feb(d1) and _is_last_of_feb(d2):
        dd2 = 30
    if _is_last_of_feb(d1):
        dd1 = 30
    if dd2 == 31 and dd1 >= 30:
        dd2 = 30
    if dd1 == 31:
        dd1 = 30
    return 360 * (y2 - y1) + 30 * (m2 - m1) + (dd2 - dd1)


def days_30e_360(d1: date, d2: date) -> int:
    dd1 = min(d1.day, 30)
    dd2 = min(d2.day, 30)
    return 360 * (d2.year - d1.year) + 30 * (d2.month - d1.month) + (dd2 - dd1)


def _days_in_year(y: int) -> int:
    return 366 if (y % 4 == 0 and y % 100 != 0) or y % 400 == 0 else 365


def _act_act_isda(d1: date, d2: date) -> float:
    if d1 == d2:
        return 0.0
    if d1.year == d2.year:
        return (d2 - d1).days / _days_in_year(d1.year)
    first = (date(d1.year + 1, 1, 1) - d1).days / _days_in_year(d1.year)
    last = (d2 - date(d2.year, 1, 1)).days / _days_in_year(d2.year)
    return first + (d2.year - d1.year - 1) + last


def year_fraction(
    dc: DayCount, d1: date, d2: date,
    ref_start: date | None = None, ref_end: date | None = None, freq: int = 2,
) -> float:
    if d2 < d1:
        return -year_fraction(dc, d2, d1, ref_start, ref_end, freq)
    if dc is DayCount.THIRTY_360_US:
        return days_30_360_us(d1, d2) / 360
    if dc is DayCount.THIRTY_E_360:
        return days_30e_360(d1, d2) / 360
    if dc is DayCount.ACT_360:
        return (d2 - d1).days / 360
    if dc is DayCount.ACT_365F:
        return (d2 - d1).days / 365
    if dc is DayCount.ACT_ACT_ISDA:
        return _act_act_isda(d1, d2)
    if dc is DayCount.ACT_ACT_ICMA:
        if ref_start is None or ref_end is None:
            raise ValueError("ACT/ACT ICMA needs the reference coupon period")
        # ponytail: d1..d2 must sit inside one (possibly notional) reference
        # period; long stubs spanning several notional periods are not split.
        return (d2 - d1).days / (freq * (ref_end - ref_start).days)
    raise ValueError(f"unknown day count {dc}")
