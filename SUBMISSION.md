**Submission Header:** Problem 1 – High-Precision Bond Pricing Engine
**Candidate Name:** _TODO_
**Institution & Roll Identifier:** _TODO_ | _TODO_
**GitHub Repository Link:** _TODO_
**Target Commit Hash:** _TODO_

## 1. Problem Definition
From a term sheet and a market quote, produce price, accrued and risk: deterministic, convention-correct to the cent, fast enough to reprice a book every tick. I read "price elasticity of demand" as the price's sensitivity to yield: duration, convexity, DV01, and elasticity `(dP/P)/(dy/y) = −D_mod·y`.

## 2. Solution Approach
1. User supplies a CSV of term sheets plus a quote (yield or clean).
2. Rows are validated; a bad row gets an `error` reason, the batch continues.
3. Output: clean/dirty price, accrued, YTM, Macaulay/modified duration, convexity, DV01, elasticity.

**Trade-offs:** float64 rather than `Decimal`. Pricing involves `pow`/`exp`, which `Decimal` can't vectorize, and float64 keeps relative error near 1e-15, far below a cent. Output is rounded to 10 dp so runs are byte-identical.

## 3. User Interface
CLI only (`price`, `sample`, `bench`); the engine is a library for desk systems.

## 4. Architecture & Formulation
Street convention: `dirty = Σ CF_k (1+y/f)^-(w+k)`, where `w = DSC/E` is the fraction of the current period left to run.
- **Schedule:** rolled backward from maturity, with every date computed *from maturity* rather than chained. Chaining drifts Aug-31 → Feb-28 → Aug-28. Accrual uses unadjusted dates. Payment dates use Following/ModFollowing/Preceding against a holiday set.
- **Coupons:** bond-basis conventions (30/360, 30E/360, ACT/ACT ICMA) pay exactly `c/f` on regular periods. Actual-day conventions pay `c·yf`. Stubs use the day count, with ICMA notional periods.
- **Yield solver:** Newton with the analytic derivative, starting from the coupon rate. Any step that leaves the bracket `[-50%, 1000%]` is replaced by bisection. Price is strictly monotone in yield, so convergence is guaranteed.
- **Hot path:** schedules are cached per term sheet (they never change with market data). `batch.Book` flattens all cash flows into CSR arrays, so a tick costs one `exp` and one `np.add.reduceat` for the whole book.

## 5. Invariants & Edge Conditions
Property tests (Hypothesis draws ~100 random term sheets per property per run, never fixed samples):
- price → yield → price round-trips to 1e-9;
- price strictly decreasing in yield;
- par bond prices at exactly 100 on coupon dates, and ≤ 100 between them (`(1+x)^a ≤ 1+ax`);
- accrued is 0 on coupon dates and bounded by the period coupon;
- duration and convexity agree with finite differences;
- the schedule tiles `[issue, maturity]` with no gaps or overlaps and at most one front stub;
- the vectorized book equals the scalar engine;
- output is byte-identical across runs.

**Parity:** 300 random bonds against QuantLib 1.44 per run (ICMA with stubs, 30/360 US), agreeing to 1e-9.

**Rejected inputs:** settlement outside bond life, non-positive/NaN/unreachable price, bad frequency/day count/dates.

**Convention divergences:** on 30/360 periods with a 31st/month-end endpoint, QuantLib discounts by summing 30/360 fractions. I use SIA's `w = DSC/E` with `E = 360/f`. These differ by up to ~0.02 per 100 face, so parity is asserted only off month-ends.

## 6. Benchmarks
Measured on an AMD Zen 3 (16 threads), Windows 11, Python 3.13, numpy 2.5.5, single thread, using `bench -n 5000` (2,445 live bonds, freq 1/2/4/12, tenors 1–30y):

| Metric | Result |
|---|---|
| Yield solve (warm) | p50 249 µs, p99 818 µs, p99.9 1.1 ms |
| Whole-book reprice | 0.82 M bond-prices/s (3.0 ms per tick) |
| Schedule build (one-off) | 586 µs/bond |
| 1,000-bond sample CSV, end-to-end | 0.75 s |

## 7. Trade-offs & Scalability
- **Space vs. time:** schedules are cached, so memory grows O(total cash flows) in exchange for O(1) schedule work per tick.
- **At 10×:**
  1. Schedule construction (pure Python, ~6 µs/period): persist schedules keyed by a term-sheet hash, or port `generate` to Rust/numba.
  2. The scalar solver is per-bond Python: vectorize Newton across the book, since every bond's iteration is independent.
  3. Single-threaded: shard the book across processes by issuer.
- **Not built:** floaters, callables/OAS, long stubs, ex-dividend periods, curves.

## 8. AI Assistance Audit Log
Tool: Claude Code (Claude Opus). Flaws it introduced and how they were caught:
1. **Wrong 30/360 variant.** The code applied the last-of-February rule but was labelled ISDA "Bond Basis", which has no such rule. QuantLib parity on accrued interest failed (6.25 vs 6.319). Diagnosis: Bond Basis and 30/360 US (SIA) differ exactly there. Fix: relabelled the convention and compared against `Thirty360.USA`.
2. **Coupon amounts from the day count.** Regular 30/360 coupons were computed as `c·days360/360`, so an Aug-31→Feb-28 period paid 178/360 of a coupon. Real bonds pay exactly `c/f`. Fixed via `fixed_regular_coupon`.
3. **Solver overflow.** The lower bracket was set at the mathematical bound `y > −f`. For monthly bonds `(1+y/f)^-360` overflowed. Hypothesis found it with a zero-coupon monthly bond. The bracket is now an economic bound, −50%.
