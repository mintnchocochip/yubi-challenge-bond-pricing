# yubi-challenge-bond-pricing

A deterministic fixed-rate bond pricing engine: term sheet → schedule → cash flows →
price ↔ yield, accrued interest, duration, convexity and DV01. Its output matches
QuantLib to 1e-9.

## Run (one command)

```bash
docker build -t bondpricer . && docker run --rm bondpricer
```

or `make run`. The build installs pinned dependencies and **runs the full test suite**.
If any invariant fails, the image does not build. The container then prices
`data/sample_bonds.csv` and runs the benchmark. The whole run takes well under 3 minutes.

Local, without Docker:

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
export PYTHONPATH=src
python -m pytest -q                                       # 52 tests incl. Hypothesis property tests
python -m bondpricer price data/sample_bonds.csv -o out/priced.csv
python -m bondpricer sample -n 5000 --seed 42 -o oos.csv  # fresh out-of-sample input
python -m bondpricer bench
```

## Execution flow

```
CSV row ──parse/validate──▶ Bond (frozen term sheet)
                               │  .schedule (cached_property: built once per term sheet)
                               ▼
               schedule.generate: roll back from maturity, EOM, stub, BDC
                               ▼
     pricing.discount_inputs(settle): cash flows CF_k, exponents w + k
                               ▼
     ┌── dirty = Σ CF_k (1+y/f)^-(w+k)  ──▶ clean = dirty − accrued
     └── yield_from_clean: Newton + bisection safeguard (always converges)
                               ▼
        analytics: Macaulay/modified duration, convexity, DV01, yield elasticity

batch.Book: the same flows flattened (CSR) for vectorized whole-book repricing on each tick
```

| Module | Responsibility |
|---|---|
| `daycount.py` | 30/360 US (SIA), 30E/360, ACT/360, ACT/365F, ACT/ACT ISDA, ACT/ACT ICMA |
| `schedule.py` | Coupon dates, end-of-month rule, short front stubs, business-day conventions |
| `pricing.py` | Bond model, price/yield, accrued, risk measures |
| `batch.py` | Vectorized repricing for market-data ticks |
| `__main__.py` | CLI: `price`, `sample`, `bench` |

## Input format

`id,issue,maturity,coupon,freq,day_count,settle,quote_type,quote`, where `quote_type` is
`yield` (decimal, e.g. 0.0725) or `clean` (per 100 face). Invalid rows are reported in
the `error` column. They never abort the batch.
