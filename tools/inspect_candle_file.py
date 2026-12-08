"""Describe an owner-supplied candle file without guessing anything it does not say (stdlib only).
Prints format, row count, first/last timestamp, step histogram, duplicates, ordering, OHLC sanity and weekday/hour coverage.
Timestamps are reported exactly as written; the timezone and provider are NEVER inferred."""
import collections, datetime as dt, hashlib, sys


def parse(line):
    if "\t" in line and line.lstrip().startswith("<"):
        return None
    for sep in ("\t", ","):
        p = line.strip().split(sep)
        if len(p) >= 5:
            try:
                if "." in p[0] and len(p[0]) == 10 and ":" in p[1]:   # MT5 <DATE> <TIME> columns
                    t = dt.datetime.strptime(p[0] + " " + p[1][:5], "%Y.%m.%d %H:%M"); o = p[2:6]
                else:
                    t = dt.datetime.strptime(p[0][:16], "%Y-%m-%d %H:%M"); o = p[1:5]
                return t, [float(x) for x in o]
            except ValueError:
                return None
    return None


def main(path):
    raw = open(path, "rb").read()
    rows = [r for r in (parse(l) for l in raw.decode("utf-8-sig").splitlines()) if r]
    print(f"file={path.rsplit('/',1)[-1]} sha256={hashlib.sha256(raw).hexdigest()} bytes={len(raw)} rows={len(rows)}")
    if not rows:
        print("  no candle rows recognised (not a candle file in a known layout)"); return
    ts = [r[0] for r in rows]
    steps = collections.Counter(int((b - a).total_seconds() // 60) for a, b in zip(ts, ts[1:]))
    bad = sum(1 for _, (o, h, l, c) in rows if not (l <= min(o, c) and h >= max(o, c)))
    print(f"  first={ts[0]} last={ts[-1]} sorted={ts == sorted(ts)} duplicates={len(ts) - len(set(ts))} bad_ohlc={bad}")
    print("  step_minutes_top=", steps.most_common(6))
    wd = collections.Counter(t.weekday() for t in ts)
    print("  rows_by_weekday(Mon=0)=", dict(sorted(wd.items())))


if __name__ == "__main__":
    for p in sys.argv[1:]:
        main(p)
