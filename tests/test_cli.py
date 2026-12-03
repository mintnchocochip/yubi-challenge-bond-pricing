import csv
from datetime import date

import pytest

from bondpricer import Bond, DayCount, clean_from_yield
from bondpricer.__main__ import IN_COLS, main, random_rows


def _write(path, rows):
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, IN_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def _read(path):
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def test_output_is_byte_identical_across_runs(tmp_path):
    src = tmp_path / "in.csv"
    _write(src, random_rows(300, seed=99))
    main(["price", str(src), "-o", str(tmp_path / "a.csv")])
    main(["price", str(src), "-o", str(tmp_path / "b.csv")])
    assert (tmp_path / "a.csv").read_bytes() == (tmp_path / "b.csv").read_bytes()


def test_bad_rows_are_reported_not_fatal(tmp_path):
    good = dict(id="ok", issue="2020-01-15", maturity="2030-01-15", coupon="0.05", freq="2",
                day_count="ACT/ACT ICMA", settle="2024-03-01", quote_type="yield", quote="0.05")
    bad = [
        {**good, "id": "freq", "freq": "3"},
        {**good, "id": "dc", "day_count": "ACT/999"},
        {**good, "id": "date", "maturity": "2030-02-30"},
        {**good, "id": "settle", "settle": "2031-01-01"},
        {**good, "id": "qt", "quote_type": "spread"},
        {**good, "id": "neg", "quote_type": "clean", "quote": "-1"},
        {**good, "id": "nan", "coupon": "abc"},
    ]
    _write(tmp_path / "in.csv", [good, *bad])
    main(["price", str(tmp_path / "in.csv"), "-o", str(tmp_path / "out.csv")])
    out = {r["id"]: r for r in _read(tmp_path / "out.csv")}
    assert out["ok"]["error"] == "" and float(out["ok"]["clean"]) > 0
    for b in bad:
        assert out[b["id"]]["error"], b["id"]
        assert out[b["id"]]["clean"] == ""


def test_clean_quote_round_trips_through_cli(tmp_path):
    bond = Bond(date(2021, 5, 3), date(2031, 8, 31),
                0.0725, 2, DayCount.ACT_ACT_ICMA)
    settle = date(2026, 2, 27)
    clean = clean_from_yield(bond, settle, 0.081)
    _write(tmp_path / "in.csv", [dict(id="x", issue="2021-05-03", maturity="2031-08-31", coupon="0.0725",
                                      freq="2", day_count="ACT/ACT ICMA", settle="2026-02-27",
                                      quote_type="clean", quote=repr(clean))])
    main(["price", str(tmp_path / "in.csv"), "-o", str(tmp_path / "out.csv")])
    assert float(_read(tmp_path / "out.csv")[0]["ytm"]) == pytest.approx(0.081, abs=1e-10)
