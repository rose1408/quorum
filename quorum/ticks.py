"""Turn broker tick files (for example Exness tick history) into completed OHLC candles.

Offline research helper. Standard library only; it reads local files and never touches a network or an account.
Bars use the bid by default because bid-based candles match what a chart shows; `mid` is available for comparison.
A bar is emitted only when a later bar has started, so the still-forming last bar is never written.
"""
from __future__ import annotations

import calendar
import csv
import io
import statistics
import sys
import zipfile
from typing import Iterable, Iterator

_TIME = ("timestamp", "time", "datetime", "date", "gmt time")
_BID = ("bid",)
_ASK = ("ask",)


def _epoch(text: str) -> float:
    t = text.strip().strip('"').replace("Z", "").replace("T", " ")
    date, _, clock = t.partition(" ")
    date = date.replace(".", "-").replace("/", "-")
    y, mo, d = (int(x) for x in date.split("-"))
    clock, _, frac = clock.partition(".")
    h, mi, s = (int(x) for x in (clock.split(":") + ["0", "0"])[:3])
    return calendar.timegm((y, mo, d, h, mi, s)) + (float("0." + frac) if frac else 0.0)


def _lines(path: str) -> Iterator[str]:
    if path.lower().endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.lower().endswith((".csv", ".txt"))]
            if not names:
                raise ValueError("no .csv/.txt file inside " + path)
            for n in sorted(names):
                with z.open(n) as f:
                    for raw in io.TextIOWrapper(f, encoding="utf-8-sig", newline=""):
                        yield raw
    else:
        with open(path, encoding="utf-8-sig", newline="") as f:
            for raw in f:
                yield raw


def read_ticks(path: str, utc_offset_hours: float = 0.0) -> Iterator[tuple]:
    """Yield (epoch_seconds_utc, bid, ask). Columns are found by header name, so column order does not matter."""
    cols = None
    for row in csv.reader(_lines(path)):
        if not row or not "".join(row).strip():
            continue
        low = [c.strip().strip('"').lower() for c in row]
        if cols is None:
            def find(names):
                for n in names:
                    if n in low:
                        return low.index(n)
                return None
            t, b, a = find(_TIME), find(_BID), find(_ASK)
            if t is None or b is None or a is None:
                raise ValueError("tick file needs Timestamp, Bid and Ask columns; header was: " + ",".join(row))
            cols = (t, b, a)
            continue
        try:
            ts = _epoch(row[cols[0]]) - utc_offset_hours * 3600
            bid, ask = float(row[cols[1]]), float(row[cols[2]])
        except (ValueError, IndexError):
            raise ValueError("unreadable tick row: " + ",".join(row)[:120])
        if not (bid > 0 and ask > 0) or ask < bid:
            continue  # crossed or zero quotes are bad ticks, skipped rather than guessed
        yield ts, bid, ask


def candles_from_ticks(ticks: Iterable[tuple], tf_s: int, price: str = "bid") -> list:
    """Completed candles [epoch_open, o, h, l, c], strictly increasing; ticks must be in time order."""
    if price not in ("bid", "mid"):
        raise ValueError("price must be bid or mid")
    out, cur, last_ts = [], None, None
    for ts, bid, ask in ticks:
        if last_ts is not None and ts < last_ts:
            raise ValueError("ticks are not in time order")
        last_ts = ts
        p = bid if price == "bid" else (bid + ask) / 2
        b = int(ts // tf_s) * tf_s
        if cur is None or b != cur[0]:
            if cur is not None:
                out.append(cur)
            cur = [b, p, p, p, p]
        else:
            cur[2] = max(cur[2], p)
            cur[3] = min(cur[3], p)
            cur[4] = p
    return out  # the final, still-forming bar in `cur` is deliberately dropped


def write_csv(candles: list, path: str) -> None:
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["time", "open", "high", "low", "close"])
        for e, o, h, l, c in candles:
            w.writerow([e, round(o, 5), round(h, 5), round(l, 5), round(c, 5)])


def compare(a: list, b: list) -> dict:
    """Compare two candle lists on matching open times: close difference in price and in percent."""
    bm = {c[0]: c for c in b}
    diffs = [(c[4] - bm[c[0]][4], (c[4] / bm[c[0]][4] - 1) * 100) for c in a if c[0] in bm]
    if not diffs:
        return {"matched": 0}
    d = [x for x, _ in diffs]
    pct = [abs(p) for _, p in diffs]
    return {"matched": len(diffs), "mean_diff": statistics.fmean(d), "median_abs_diff": statistics.median(abs(x) for x in d),
            "max_abs_diff": max(abs(x) for x in d), "mean_abs_pct": statistics.fmean(pct)}


def main(argv: list) -> int:
    import argparse
    p = argparse.ArgumentParser(description="Tick file(s) to completed OHLC candles")
    p.add_argument("ticks", nargs="+", help=".csv/.txt/.zip tick files, in chronological order")
    p.add_argument("--tf", type=int, default=300, help="timeframe seconds (default 300)")
    p.add_argument("--price", default="bid", choices=["bid", "mid"])
    p.add_argument("--utc-offset", type=float, default=0.0, help="hours the file's clock is ahead of UTC")
    p.add_argument("--out", required=True)
    p.add_argument("--compare", help="candle CSV to compare closes against (quorum candle format)")
    a = p.parse_args(argv)

    def chain():
        for path in a.ticks:
            yield from read_ticks(path, a.utc_offset)
    candles = candles_from_ticks(chain(), a.tf, a.price)
    write_csv(candles, a.out)
    print("wrote %d completed candles to %s" % (len(candles), a.out))
    if a.compare:
        from .data import load_candles
        other = [[c.ts, c.open, c.high, c.low, c.close] for c in load_candles(a.compare)]
        print(compare(candles, other))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
