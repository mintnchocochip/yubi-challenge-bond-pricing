"""Fixed-rate bond pricing: yield <-> price, accrued interest, risk measures.

Street convention (ICMA / Bloomberg YA "street"):
    dirty = sum_k CF_k / (1 + y/f) ** (w + k),   k = 0..n-1
where w is the fraction of the current coupon period left until the next
coupon, measured with the bond's own day count. All prices are per 100 face.
"""
import math
from dataclasses import dataclass, field
from datetime import date
from functools import cached_property

import numpy as np

from .daycount import DayCount, year_fraction
from .schedule import BDC, Period, generate

FACE = 100.0
FIXED_COUPON_CONVENTIONS = frozenset(
    {DayCount.THIRTY_360_US, DayCount.THIRTY_E_360, DayCount.ACT_ACT_ICMA}
)


@dataclass(frozen=True)
class Bond:
    issue: date
    maturity: date
    coupon: float              # annual rate, 0.05 = 5%
    freq: int = 2
    day_count: DayCount = DayCount.THIRTY_360_US
    eom: bool = True
    bdc: BDC = BDC.FOLLOWING
    holidays: frozenset[date] = field(default=frozenset(), compare=False)

    def __post_init__(self):
        if not (0 <= self.coupon < 1):
            raise ValueError(f"coupon must be in [0, 1), got {self.coupon}")
        if not isinstance(self.day_count, DayCount):
            object.__setattr__(self, "day_count", DayCount(self.day_count))

    @cached_property
    def schedule(self) -> tuple[Period, ...]:
        # Schedule depends only on the term sheet, never on market data, so it
        # is built once per bond and reused on every reprice.
        return tuple(generate(self.issue, self.maturity, self.freq, self.eom, self.bdc, self.holidays))

    def yf(self, d1: date, d2: date, p: Period) -> float:
        return year_fraction(self.day_count, d1, d2, p.ref_start, p.ref_end, self.freq)

    @property
    def fixed_regular_coupon(self) -> bool:
        # Bond-basis conventions pay exactly coupon/freq on every regular period,
        # even when the day count says 178/360 (Aug-31 -> Feb-28). Actual-day
        # conventions (ACT/360, ACT/365F, ACT/ACT ISDA) pay rate * actual fraction.
        return self.day_count in FIXED_COUPON_CONVENTIONS

    def period_length(self, p: Period) -> float:
        """Length E of a (notional) coupon period, in years, used to measure w."""
        if self.fixed_regular_coupon:
            return 1 / self.freq
        return self.yf(p.ref_start, p.ref_end, p)

    def coupon_amount(self, p: Period) -> float:
        if self.fixed_regular_coupon and not p.is_stub:
            return FACE * self.coupon / self.freq
        return FACE * self.coupon * self.yf(p.accrual_start, p.accrual_end, p)

    def cashflows(self) -> list[tuple[date, float]]:
        flows = [(p.payment_date, self.coupon_amount(p)) for p in self.schedule]
        d, c = flows[-1]
        flows[-1] = (d, c + FACE)
        return flows


@dataclass(frozen=True, slots=True)
class Analytics:
    clean: float
    dirty: float
    accrued: float
    ytm: float
    macaulay_duration: float
    modified_duration: float
    convexity: float
    dv01: float               # price change per 1bp, per 100 face
    yield_elasticity: float   # (dP/P) / (dy/y) = -ModDur * y


def _current_period(bond: Bond, settle: date) -> int:
    if not (bond.issue <= settle < bond.maturity):
        raise ValueError(f"settlement {settle} outside [{bond.issue}, {bond.maturity})")
    for i, p in enumerate(bond.schedule):
        if p.accrual_start <= settle < p.accrual_end:
            return i
    raise AssertionError("unreachable: schedule covers [issue, maturity)")


def accrued_interest(bond: Bond, settle: date) -> float:
    p = bond.schedule[_current_period(bond, settle)]
    return FACE * bond.coupon * bond.yf(p.accrual_start, settle, p)


def discount_inputs(bond: Bond, settle: date) -> tuple[np.ndarray, np.ndarray]:
    """Cashflows and their exponents (in coupon periods) from settlement."""
    i = _current_period(bond, settle)
    periods = bond.schedule[i:]
    p0 = periods[0]
    w = bond.yf(settle, p0.accrual_end, p0) / bond.period_length(p0)
    cfs = np.array([bond.coupon_amount(p) for p in periods])
    cfs[-1] += FACE
    return cfs, w + np.arange(len(cfs), dtype=float)


def _dirty_and_derivs(cfs: np.ndarray, ts: np.ndarray, y: float, f: int):
    """Dirty price, dP/dy and d2P/dy2 from one vector of discounted flows."""
    base = 1 + y / f
    pv = cfs * np.exp(-ts * math.log(base))
    p = float(pv.sum())
    d1 = -float((ts * pv).sum()) / (f * base)
    d2 = float((ts * (ts + 1) * pv).sum()) / (f * f * base * base)
    return p, d1, d2


def dirty_from_yield(bond: Bond, settle: date, y: float) -> float:
    cfs, ts = discount_inputs(bond, settle)
    return _dirty_and_derivs(cfs, ts, y, bond.freq)[0]


def clean_from_yield(bond: Bond, settle: date, y: float) -> float:
    return dirty_from_yield(bond, settle, y) - accrued_interest(bond, settle)


def yield_from_clean(bond: Bond, settle: date, clean: float, tol: float = 1e-12) -> float:
    """Newton on the analytic derivative, safeguarded by a bisection bracket.

    Price is strictly decreasing in y for positive cashflows, so the root is
    unique. Newton converges quadratically from y0=coupon; any step that leaves
    the bracket or fails to shrink the residual is replaced by a bisection step,
    so convergence is guaranteed (worst case linear) for any valid input.
    """
    if not (clean > 0 and math.isfinite(clean)):
        raise ValueError(f"clean price must be positive and finite, got {clean}")
    f = bond.freq
    target = clean + accrued_interest(bond, settle)
    cfs, ts = discount_inputs(bond, settle)
    # Mathematical floor is y > -f, but (1 + y/f)^-360 overflows float long before
    # that. -50% .. +1000% covers every real market, distressed paper included.
    lo, hi = -0.5, 10.0
    if not (_dirty_and_derivs(cfs, ts, hi, f)[0] <= target <= _dirty_and_derivs(cfs, ts, lo, f)[0]):
        raise ValueError(f"no yield in [{lo:.4f}, {hi}] reproduces clean price {clean}")
    y = bond.coupon
    for _ in range(200):
        p, dp, _ = _dirty_and_derivs(cfs, ts, y, f)
        err = p - target
        if abs(err) < tol:
            return y
        if err > 0:
            lo = y          # price too high -> yield too low
        else:
            hi = y
        y_new = y - err / dp if dp != 0 else math.nan
        y = y_new if lo < y_new < hi else (lo + hi) / 2
        if hi - lo < 1e-15:
            return y
    raise ArithmeticError("yield solver failed to converge")  # unreachable in practice


def analytics(bond: Bond, settle: date, y: float) -> Analytics:
    f = bond.freq
    cfs, ts = discount_inputs(bond, settle)
    dirty, d1, d2 = _dirty_and_derivs(cfs, ts, y, f)
    acc = accrued_interest(bond, settle)
    mod = -d1 / dirty
    return Analytics(
        clean=dirty - acc,
        dirty=dirty,
        accrued=acc,
        ytm=y,
        macaulay_duration=mod * (1 + y / f),
        modified_duration=mod,
        convexity=d2 / dirty,
        dv01=-d1 * 1e-4,
        yield_elasticity=-mod * y,
    )
