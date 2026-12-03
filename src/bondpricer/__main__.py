"""CLI.

    python -m bondpricer price data/sample_bonds.csv -o out/priced.csv
    python -m bondpricer bench
    python -m bondpricer sample -n 1000 --seed 7 -o data/oos.csv
"""
import argparse
import csv
import random
import sys
import time
from datetime import date, timedelta

import numpy as np

from .batch import Book
from .daycount import DayCount
from .pricing import Bond, analytics, yield_from_clean

IN_COLS = ["id", "issue", "maturity", "coupon", "freq", "day_count", "settle", "quote_type", "quote"]
OUT_COLS = ["id", "clean", "dirty", "accrued", "ytm", "macaulay_duration", "modified_duration",
            "convexity", "dv01", "yield_elasticity", "error"]
DP = 10   # output rounding; fixes the textual output so runs are byte-identical


def parse_row(r: dict) -> tuple[Bond, date, str, float]:
    bond = Bond(
        issue=date.fromisoformat(r["issue"]),
        maturity=date.fromisoformat(r["maturity"]),
        coupon=float(r["coupon"]),
        freq=int(r["freq"]),
        day_count=DayCount(r["day_count"]),
    )
    qt = r["quote_type"].strip().lower()
    if qt not in ("yield", "clean"):
        raise ValueError(f"quote_type must be 'yield' or 'clean', got {qt!r}")
    return bond, date.fromisoformat(r["settle"]), qt, float(r["quote"])


def price_row(r: dict) -> dict:
    try:
        bond, settle, qt, quote = parse_row(r)
        y = quote if qt == "yield" else yield_from_clean(bond, settle, quote)
        a = analytics(bond, settle, y)
        out = {k: f"{getattr(a, k):.{DP}f}" for k in OUT_COLS[1:-1]}
        return {"id": r.get("id", ""), **out, "error": ""}
    except (ValueError, KeyError, TypeError) as e:
        # One bad term sheet must not take down the batch: report it per row.
        return {"id": r.get("id", ""), **{k: "" for k in OUT_COLS[1:-1]}, "error": f"{type(e).__name__}: {e}"}


def cmd_price(args) -> int:
    with open(args.input, newline="") as fh:
        rows = list(csv.DictReader(fh))
    t0 = time.perf_counter()
    out = [price_row(r) for r in rows]
    dt = time.perf_counter() - t0
    with (open(args.output, "w", newline="") if args.output else sys.stdout) as fh:
        w = csv.DictWriter(fh, OUT_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(out)
    bad = sum(1 for o in out if o["error"])
    print(f"priced {len(out) - bad}/{len(out)} bonds ({bad} rejected) in {dt * 1e3:.1f} ms", file=sys.stderr)
    return 0


def random_rows(n: int, seed: int) -> list[dict]:
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        issue = date(2005, 1, 1) + timedelta(days=rng.randrange(20 * 365))
        mat = issue + timedelta(days=rng.randrange(365, 30 * 365))
        settle = issue + timedelta(days=rng.randrange((mat - issue).days))
        quote_type = rng.choice(["yield", "clean"])
        quote = round(rng.uniform(0.0, 0.14), 6) if quote_type == "yield" else round(rng.uniform(60, 130), 4)
        rows.append(dict(
            id=f"B{i:06d}", issue=issue, maturity=mat, coupon=rng.choice([0, 0.0375, 0.0725, 0.0915, 0.105]),
            freq=rng.choice([1, 2, 4, 12]), day_count=rng.choice(list(DayCount)).value,
            settle=settle, quote_type=quote_type, quote=quote,
        ))
    return rows


def cmd_sample(args) -> int:
    with open(args.output, "w", newline="") as fh:
        w = csv.DictWriter(fh, IN_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(random_rows(args.n, args.seed))
    return 0


def cmd_bench(args) -> int:
    settle = date(2030, 6, 15)   # one common settlement so the whole book reprices per tick
    bonds = [
        Bond(r["issue"], r["maturity"], r["coupon"], r["freq"], DayCount(r["day_count"]))
        for r in random_rows(args.n, seed=12345)
        if r["issue"] <= settle < r["maturity"]
    ]
    rng = np.random.default_rng(0)

    t0 = time.perf_counter()
    for b in bonds:
        b.schedule   # build + cache schedules: a one-off per term sheet, timed separately
    sched = time.perf_counter() - t0

    lat = []
    for b in bonds[:2000]:
        clean = 100 * float(rng.uniform(0.7, 1.2))
        t0 = time.perf_counter_ns()
        try:
            yield_from_clean(b, settle, clean)
        except ValueError:
            continue
        lat.append(time.perf_counter_ns() - t0)
    p50, p99, p999 = np.percentile(lat, [50, 99, 99.9]) / 1e3

    t0 = time.perf_counter()
    book = Book(bonds, settle)
    build = time.perf_counter() - t0
    ticks = 50
    ys = rng.uniform(0.0, 0.12, size=(ticks, len(bonds)))
    t0 = time.perf_counter()
    for y in ys:
        book.clean(y)
    dt = time.perf_counter() - t0

    print(f"bonds in book           : {len(bonds)}")
    print(f"schedule generation     : {sched * 1e3:.1f} ms total, {sched / len(bonds) * 1e6:.1f} us/bond")
    print(f"yield solve latency (us): p50={p50:.1f} p99={p99:.1f} p99.9={p999:.1f}  (n={len(lat)}, warm schedule)")
    print(f"book build (matrices)   : {build * 1e3:.1f} ms")
    print(f"vectorized reprice      : {ticks * len(bonds) / dt / 1e6:.2f} M bond-prices/s "
          f"({dt / ticks * 1e3:.2f} ms per full-book tick)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="bondpricer")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("price", help="price a CSV of bonds")
    p.add_argument("input")
    p.add_argument("-o", "--output")
    p.set_defaults(fn=cmd_price)
    s = sub.add_parser("sample", help="generate random (out-of-sample) input")
    s.add_argument("-n", type=int, default=1000)
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("-o", "--output", required=True)
    s.set_defaults(fn=cmd_sample)
    b = sub.add_parser("bench", help="latency / throughput benchmark")
    b.add_argument("-n", type=int, default=20000)
    b.set_defaults(fn=cmd_bench)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
