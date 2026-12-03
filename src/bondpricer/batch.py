"""Vectorized repricing for the market-data hot path.

Term sheets change rarely, yields change every tick. So every bond's cashflows
and discount exponents are laid out once into flat arrays (CSR style: one
segment per bond, no padding), and each tick is a handful of numpy calls:
expand the per-bond log discount base, exp, multiply, segment-sum.
"""
from datetime import date

import numpy as np

from .pricing import Bond, accrued_interest, discount_inputs


class Book:
    def __init__(self, bonds: list[Bond], settle: date):
        rows = [discount_inputs(b, settle) for b in bonds]
        lengths = np.array([len(cfs) for cfs, _ in rows])
        self.cf = np.concatenate([cfs for cfs, _ in rows])
        self.t = np.concatenate([ts for _, ts in rows])
        self.owner = np.repeat(np.arange(len(bonds)), lengths)   # flow -> bond index
        self.starts = np.concatenate(([0], np.cumsum(lengths)[:-1]))
        self.freq = np.array([b.freq for b in bonds], dtype=float)
        self.accrued = np.array([accrued_interest(b, settle) for b in bonds])

    def dirty(self, yields: np.ndarray) -> np.ndarray:
        log_base = np.log1p(np.asarray(yields, dtype=float) / self.freq)
        pv = self.cf * np.exp(-self.t * log_base[self.owner])
        return np.add.reduceat(pv, self.starts)

    def clean(self, yields: np.ndarray) -> np.ndarray:
        return self.dirty(yields) - self.accrued
