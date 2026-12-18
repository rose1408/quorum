"""Local-only research on the owner's own computer: MT5 CSV in, report out. Reuses the existing parser, gap logic, discovery rounds, Pine interpreter and holdout ledger.

Nothing here opens a network connection, sends telemetry, calls an AI service or writes outside the folder you name with --out.
Restricted broker data stays where you put it. No orders are placed. Synthetic files are used for the tests."""
import argparse, csv, hashlib, io, json, os, sqlite3, statistics, sys, time
from datetime import datetime, timezone

from .types import Candle

MIN_QUALIFIED_BARS = 1000      # same threshold as the cloud gate; never lowered here
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


class LocalDataError(ValueError):
    pass


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _num(x):
    return float(x.replace(",", "")) if x not in ("", None) else None


def load_mt5_csv(path, *, utc_offset_seconds=0):
    """MT5 export (tab, comma or semicolon; <DATE>,<TIME> or one time column). Returns (candles, spreads_points, report).
    Refuses conflicting duplicates and out-of-order or invalid bars instead of repairing them. The server UTC offset must come from verified evidence."""
    text = open(path, "r", encoding="utf-8-sig", errors="strict").read()
    if "\x00" in text:
        raise LocalDataError("binary content")
    first = text.splitlines()[0] if text else ""
    delim = "\t" if "\t" in first else ";" if ";" in first and "," not in first else ","
    rd = csv.reader(io.StringIO(text), delimiter=delim)
    head = [h.strip().strip("<>").lower() for h in next(rd)]
    ix = {h: i for i, h in enumerate(head)}
    for need in ("open", "high", "low", "close"):
        if need not in ix:
            raise LocalDataError(f"missing column {need}")
    if "date" not in ix:
        raise LocalDataError("missing date column")
    out, spreads, seen, bad = [], [], {}, {"duplicates_identical": 0, "invalid_ohlc": 0, "out_of_order": 0}
    prev = None
    for row in rd:
        if not row:
            continue
        d = row[ix["date"]].strip()
        t = row[ix["time"]].strip() if "time" in ix else ""
        s = (d + " " + t).strip().replace("T", " ")
        dt = None
        for fmt in ("%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
            try:
                dt = datetime.strptime(s, fmt)
                break
            except ValueError:
                pass
        if dt is None:
            raise LocalDataError(f"unreadable time: {s!r}")
        ts = int(dt.replace(tzinfo=timezone.utc).timestamp()) - utc_offset_seconds
        o, h, l, c = (_num(row[ix[k]]) for k in ("open", "high", "low", "close"))
        if None in (o, h, l, c) or not (l <= min(o, c) and h >= max(o, c) and h >= l and min(o, h, l, c) > 0):
            bad["invalid_ohlc"] += 1
            raise LocalDataError(f"invalid OHLC at {s}")
        if ts in seen:
            if seen[ts] != (o, h, l, c):
                raise LocalDataError(f"conflicting duplicate timestamp {s}")
            bad["duplicates_identical"] += 1
            continue
        if prev is not None and ts < prev:
            raise LocalDataError(f"out-of-order timestamp {s}")
        seen[ts] = (o, h, l, c)
        prev = ts
        out.append(Candle(ts, o, h, l, c))
        spreads.append(_num(row[ix["spread"]]) if "spread" in ix else None)
    if len(out) < 3:
        raise LocalDataError("too few rows")
    tf = int(statistics.median(b.ts - a.ts for a, b in zip(out, out[1:])))
    off = sum(1 for c in out if c.ts % tf)
    return out, spreads, {"file": os.path.basename(path), "sha256": sha256_file(path), "rows": len(out), "tf_seconds": tf, "off_grid_bars": off,
                          "first_utc": out[0].ts, "last_utc": out[-1].ts, "utc_offset_seconds_applied": utc_offset_seconds, **bad}


def _minute_of_week(ts, offset):
    dt = datetime.fromtimestamp(ts + offset, tz=timezone.utc)
    return dt.weekday() * 1440 + dt.hour * 60 + dt.minute


def _parse_point(s):
    day, hm = s.split()
    h, m = hm.split(":")
    return DAYS.index(day[:3].title()) * 1440 + int(h) * 60 + int(m)


def _closed(ts, windows, offset):
    m = _minute_of_week(ts, offset)
    for a, b in windows:
        if (a <= b and a <= m < b) or (a > b and (m >= a or m < b)):
            return True
    return False


def qualify(candles, tf, profile):
    """Session-aware: a gap is explained only if every missing bar falls in a closed window the owner declared for that venue (server time).
    A continuous market declares none. Anything else is an unexplained defect and disqualifies the data before it."""
    offset = int(profile.get("server_utc_offset_seconds", 0))
    windows = [(_parse_point(w["from"]), _parse_point(w["to"])) for w in profile.get("closed_windows", [])]
    explained, unexplained, qualified_from = [], [], candles[0].ts
    for a, b in zip(candles, candles[1:]):
        if b.ts - a.ts <= tf:
            continue
        missing = range(a.ts + tf, b.ts, tf)
        gap = {"after": a.ts, "before": b.ts, "missing_bars": len(missing)}
        if all(_closed(t, windows, offset) for t in missing):
            explained.append(gap)
        else:
            unexplained.append(gap)
            qualified_from = b.ts
    n = sum(1 for c in candles if c.ts >= qualified_from)
    verdict = "QUALIFIED" if not unexplained and len(candles) >= MIN_QUALIFIED_BARS else "QUALIFIED_TAIL_ONLY" if n >= MIN_QUALIFIED_BARS else "NOT_QUALIFIED"
    return {"verdict": verdict, "qualified_from": qualified_from, "qualified_bars": n, "min_qualified_bars": MIN_QUALIFIED_BARS,
            "explained_gaps": len(explained), "unexplained_gaps": len(unexplained), "first_unexplained": unexplained[:10]}


def cost_scenarios(profile):
    """Price-unit cost per round trip for the named scenarios. Observed spreads and swap rates are dated evidence, not constants."""
    point = float(profile["point"])
    base = float(profile.get("spread_points", 0)) * point + float(profile.get("commission_price_per_unit", 0))
    return {"base": base, "stress_2x": base * 2, "stress_3x": base * 3}


def _ledger(db_path, symbol):
    from .research_ledger import ResearchLedger
    from .evolution_store import EvolutionStore
    conn = sqlite3.connect(db_path)
    return conn, ResearchLedger(conn), EvolutionStore(conn, baseline_markets=(symbol,))


CANON_PROVIDER = "LOCAL"       # the holdout ledger key never depends on file names, profile labels or how often a file is imported


def _fp(c):
    return hashlib.sha1(f"{c.ts}|{c.close:.6f}".encode()).hexdigest()[:16]


def _guard_tables(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS local_spent_bars(fp TEXT PRIMARY KEY, symbol TEXT NOT NULL, tf INTEGER NOT NULL)")


def relabel_conflict(conn, candles, symbol):
    """The same bars (time and close) that were inside a spent holdout under a different symbol label cannot be used for a fresh look."""
    _guard_tables(conn)
    tail = candles[int(len(candles) * 0.5):]
    for i in range(0, len(tail), 400):
        chunk = {_fp(c) for c in tail[i:i + 400]}
        rows = conn.execute("SELECT DISTINCT symbol FROM local_spent_bars WHERE fp IN (%s)" % ",".join("?" * len(chunk)), list(chunk)).fetchall()
        if any(r[0] != symbol for r in rows):
            return sorted({r[0] for r in rows})
    return None


def remember_spent(conn, candles, symbol, tf):
    _guard_tables(conn)
    row = conn.execute("SELECT MIN(start_ts), MAX(end_ts) FROM rl_holdouts WHERE symbol=? AND provider=? AND timeframe=?", (symbol, CANON_PROVIDER, tf)).fetchone()
    if row and row[0] is not None:
        conn.executemany("INSERT OR IGNORE INTO local_spent_bars VALUES (?,?,?)", [(_fp(c), symbol, tf) for c in candles if row[0] <= c.ts <= row[1]])
    conn.commit()


def _prepare_round(candles, tf, profile, db_path):
    from .evolution import MARKETS
    if profile["symbol"] not in MARKETS:
        raise LocalDataError("profile symbol must be one of " + ", ".join(sorted(MARKETS)))
    q = qualify(candles, tf, profile)
    if q["verdict"] == "NOT_QUALIFIED":
        return q, None, None, None, {"status": "DATA_NOT_QUALIFIED", "qualification": q}
    tail = [c for c in candles if c.ts >= q["qualified_from"]]
    conn, ledger, store = _ledger(db_path, profile["symbol"])
    other = relabel_conflict(conn, tail, profile["symbol"])
    if other:
        conn.close()
        return q, None, None, None, {"status": "HOLDOUT_SPENT_UNDER_ANOTHER_LABEL", "labels": other, "qualification": q,
                                     "explanation": "These bars were inside a holdout that was already looked at under another symbol label. No candidate was tested."}
    return q, tail, (conn, ledger, store), cost_scenarios(profile)["base"], None


def research_pine(candles, tf, profile, pine_path, db_path, now=None, qty_step=None):
    """The existing bounded Pine round on local data: baseline on the training section, input optimisation, bounded logic mutations,
    neighbour robustness, one holdout look per strategy lineage, random-entry controls and 2x cost stress. Holdout memory is in db_path."""
    from .pine_lab import research_round
    q, tail, parts, base, early = _prepare_round(candles, tf, profile, db_path)
    if early:
        return early
    conn, ledger, store = parts
    inst = {"mintick": float(profile["point"]), "qty_step": qty_step or float(profile.get("qty_step", 0.01))}
    rep = research_round(ledger, store, source=open(pine_path, encoding="utf-8").read(), candles=tail, tf=tf, symbol=profile["symbol"], provider=CANON_PROVIDER,
                         now=int(now or time.time()), spread=base, source_label="local-research", instrument=inst)
    conn.commit()
    remember_spent(conn, tail, profile["symbol"], tf)
    conn.close()
    return {"qualification": q, "round": rep, "pine_sha256": sha256_file(pine_path), "orders_enabled": False}


def discover(candles, tf, profile, db_path, now=None):
    """One discovery round on the qualified tail, via the existing gates: training screen, neighbours, one holdout look per round, nulls, stress."""
    from .step_discovery import discovery_round
    q, tail, parts, base, early = _prepare_round(candles, tf, profile, db_path)
    if early:
        return early
    conn, ledger, store = parts
    rep = discovery_round(ledger, store, candles=tail, tf=tf, symbol=profile["symbol"], provider=CANON_PROVIDER, now=int(now or time.time()),
                          spread=base, source_label="local-research", floor=0.0, unit=base or float(profile["point"]), execution_verified=False)
    conn.commit()
    remember_spent(conn, tail, profile["symbol"], tf)
    conn.close()
    keep = ("status", "reason", "candidates_tested", "rejected_on_training", "screened", "holdout_looks", "classification", "random_entry_p", "alpha_adjusted")
    return {"qualification": q, "discovery": {k: rep[k] for k in keep if k in rep}}


def evaluate_pine(candles, tf, profile, pine_path, inputs=None, qty_step=None):
    """Train-section-only evaluation of a Pine file you supply (e.g. Premium Fusion). It never reads the holdout. Reports the interpreter diagnostics too."""
    from .pine import parse, Interpreter
    from .pine_lab import metrics, split
    train, _ = split(candles)
    program, info = parse(open(pine_path, encoding="utf-8").read())
    out = {}
    for name, sp in cost_scenarios(profile).items():
        interp = Interpreter(program, info, train, tf, inputs=inputs, spread=sp,
                             instrument={"mintick": float(profile["point"]), "qty_step": qty_step or float(profile.get("qty_step", 0.01))})
        res = interp.run()
        out[name] = {"metrics": metrics(res.trades), "diag": getattr(interp, "diag", {})}
    return {"section": "TRAIN_ONLY", "scenarios": out, "pine_sha256": sha256_file(pine_path)}


def block_network():
    """Makes any attempt to open a network connection in this process raise, so a run can prove it works with the internet unplugged."""
    import socket

    def refuse(*a, **k):
        raise OSError("network access is blocked by --block-network")
    socket.socket = type("BlockedSocket", (), {"__init__": lambda self, *a, **k: refuse()})
    socket.create_connection = refuse
    socket.getaddrinfo = refuse


def smoke(out_dir, offline=True):
    """Synthetic-data acceptance run: writes a made-up MT5-style file, then checks, discovers and evaluates a tiny Pine strategy, all locally."""
    if offline:
        block_network()
    from datetime import timedelta
    import random
    os.makedirs(out_dir, exist_ok=True)
    rng, p, t0, rows = random.Random(7), 7300.0, datetime(2001, 3, 5, 0, 0), []
    prev = 0.0
    for i in range(4200):
        o = p
        d = 0.45 * prev + rng.gauss(0, 2.0)
        prev = d
        p = max(100.0, p + d)
        c = round(p, 1)
        t = t0 + timedelta(minutes=5 * i)
        rows.append((t.strftime("%Y.%m.%d"), t.strftime("%H:%M:%S"), round(o, 1), round(max(o, c) + abs(rng.gauss(0, 0.6)), 1), round(min(o, c) - abs(rng.gauss(0, 0.6)), 1), c))
    csv_path = os.path.join(out_dir, "SYNTHETIC_M5.csv")
    with open(csv_path, "w", encoding="utf-8") as f:
        f.write("<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>\n")
        for r in rows:
            f.write("\t".join(map(str, r)) + "\t1\t0\t1\n")
    profile = {"symbol": "STEP_INDEX", "provider": "SYNTHETIC_SMOKE", "point": 0.1, "spread_points": 1, "server_utc_offset_seconds": 0, "closed_windows": []}
    pine = os.path.join(out_dir, "tiny.pine")
    open(pine, "w").write('//@version=5\nstrategy("tiny synthetic", overlay=true, default_qty_type=strategy.fixed, default_qty_value=1)\n'
                          'fast = ta.ema(close, 8)\nslow = ta.ema(close, 21)\nif ta.crossover(fast, slow)\n    strategy.entry("L", strategy.long)\n'
                          'if ta.crossunder(fast, slow)\n    strategy.close("L")\n')
    candles, _, rep = load_mt5_csv(csv_path)
    tf = rep["tf_seconds"]
    result = {"network_blocked": bool(offline), "qualification": qualify(candles, tf, profile),
              "discovery": discover(candles, tf, profile, os.path.join(out_dir, "smoke_ledger.sqlite")),
              "evaluation": evaluate_pine(candles, tf, profile, pine)}
    path = os.path.join(out_dir, "report_smoke.md")
    open(path, "w", encoding="utf-8").write(render(result))
    print("Smoke test finished. Network blocked:", offline, "- report:", path)
    return result


def render(report):
    lines = ["# Local research report (stays on this computer)", "", f"Generated: {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. No orders were placed. Nothing was uploaded.", ""]
    lines += ["```json", json.dumps(report, indent=1, sort_keys=True, default=str), "```", ""]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="quorum.local_research", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sm = sub.add_parser("smoke", help="synthetic-data self test; blocks the network unless --allow-network")
    sm.add_argument("--out", required=True)
    sm.add_argument("--allow-network", action="store_true")
    for name in ("check", "discover", "evaluate", "research-pine"):
        p = sub.add_parser(name)
        p.add_argument("--csv", required=True)
        p.add_argument("--profile", required=True, help="JSON file: symbol, provider, point, spread_points, closed_windows, server_utc_offset_seconds")
        p.add_argument("--out", required=True, help="folder for the report (created if needed)")
        if name in ("discover", "research-pine"):
            p.add_argument("--ledger", default="", help="sqlite file that remembers spent holdouts (default: inside --out)")
        if name in ("evaluate", "research-pine"):
            p.add_argument("--pine", required=True)
            p.add_argument("--qty-step", type=float, default=None)
    a = ap.parse_args(argv)
    if a.cmd == "smoke":
        smoke(a.out, offline=not a.allow_network)
        return 0
    profile = json.load(open(a.profile, encoding="utf-8"))
    candles, spreads, load_rep = load_mt5_csv(a.csv, utc_offset_seconds=int(profile.get("server_utc_offset_seconds", 0)))
    tf = load_rep["tf_seconds"]
    report = {"command": a.cmd, "file": load_rep, "profile": {k: profile[k] for k in profile if k != "notes"}, "qualification": qualify(candles, tf, profile)}
    if a.cmd == "discover":
        os.makedirs(a.out, exist_ok=True)
        report.update(discover(candles, tf, profile, a.ledger or os.path.join(a.out, "holdout_ledger.sqlite")))
    elif a.cmd == "research-pine":
        os.makedirs(a.out, exist_ok=True)
        report.update(research_pine(candles, tf, profile, a.pine, a.ledger or os.path.join(a.out, "holdout_ledger.sqlite"), qty_step=a.qty_step))
    elif a.cmd == "evaluate":
        report["evaluation"] = evaluate_pine(candles, tf, profile, a.pine, qty_step=a.qty_step)
    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, f"report_{a.cmd}.md")
    open(path, "w", encoding="utf-8").write(render(report))
    print("Report written to", path, "- verdict:", report["qualification"]["verdict"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
