"""Local, advisory-only recurring research with durable evidence; no broker/order API."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
import time
from dataclasses import asdict, replace
from pathlib import Path

from .agents import AccountState, DataQualityAgent, MarketObserver, make_strategy
from .agents.strategy_analyst import Context
from .backtest import CostModel, simulate_detail, drift_adjusted_r, expectancy
from .clock import infer_timeframe
from .config import QuorumConfig
from .data import load_candles, load_news
from .profiles import PROFILES
from .scan import analyze_symbol
from .types import Vote


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(candles):
    h = hashlib.sha256()
    for c in candles:
        h.update(canonical(asdict(c)).encode())
        h.update(b"\n")
    return h.hexdigest()


def connect(path):
    db = sqlite3.connect(path, timeout=30)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS research (
            id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, policy TEXT NOT NULL,
            digest TEXT NOT NULL, bars INTEGER NOT NULL, cutoff INTEGER NOT NULL,
            created INTEGER NOT NULL, evidence TEXT NOT NULL,
            UNIQUE(symbol, policy, digest));
        CREATE TABLE IF NOT EXISTS forward_evidence (
            candidate_id INTEGER NOT NULL, digest TEXT NOT NULL, evidence TEXT NOT NULL,
            PRIMARY KEY(candidate_id, digest));
        CREATE TABLE IF NOT EXISTS errors (
            created INTEGER NOT NULL, symbol TEXT NOT NULL, message TEXT NOT NULL);
    """)
    return db


def profile_from(spec):
    base = PROFILES[spec["profile"]]
    tf = spec.get("timeframe_s", base.timeframe_s)
    if isinstance(tf, bool) or not isinstance(tf, int) or tf <= 0:
        raise ValueError("invalid timeframe")
    if not isinstance(spec.get("source"), str) or not spec["source"].strip():
        raise ValueError("data source must be identified")
    # Explicit costs are required; they are user supplied, not independently broker verified.
    cost = spec["costs"]
    for key in ("spread", "slippage", "fee", "overnight_pct"):
        if key not in cost or not math.isfinite(cost[key]) or cost[key] < 0:
            raise ValueError("missing or invalid cost: " + key)
    if not any(cost[k] > 0 for k in ("spread", "slippage", "fee", "overnight_pct")):
        raise ValueError("zero-cost research is not accepted by the learning worker")
    return replace(base, timeframe_s=tf, costs=CostModel(**cost),
                   cost_note="user-supplied cost model; not broker certified")


def run_market(db, spec, root, equity, now=None):
    now = int(time.time()) if now is None else now
    symbol = spec["symbol"]
    profile = profile_from(spec)
    candles = load_candles(str(root / spec["csv"]), spec.get("utc_offset", 0))
    if not candles or infer_timeframe(candles) != profile.timeframe_s:
        raise ValueError("missing candles or wrong timeframe")
    if candles[-1].ts + profile.timeframe_s > now:
        raise ValueError("last candle not closed")
    quality = DataQualityAgent(session_market=profile.session_market)
    result = quality.check(candles)
    if not result.ok:
        raise ValueError("; ".join(result.issues))
    news = load_news(str(root / spec["news"]), utc_offset_hours=spec.get("news_utc_offset", 0)) if spec.get("news") else ()
    if profile.name == "xau" and not news:
        raise ValueError("XAU news profile requires a calendar")
    # Cost/context changes start a new experiment lineage.
    policy = hashlib.sha256(canonical({"spec": spec, "profile": asdict(profile), "equity": equity,
                                       "engine": "learning-v1"}).encode()).hexdigest()
    digest = fingerprint(candles)
    if db.execute("SELECT 1 FROM research WHERE symbol=? AND policy=? AND digest=?",
                  (symbol, policy, digest)).fetchone():
        return "unchanged"
    # Test the prior frozen candidate only on appended candles. Refuse revised history.
    prior = db.execute("SELECT id,digest,bars,evidence FROM research WHERE symbol=? AND policy=? ORDER BY id DESC LIMIT 1",
                       (symbol, policy)).fetchone()
    if prior:
        ident, old_digest, bars, raw = prior
        old = json.loads(raw)
        if len(candles) <= bars or fingerprint(candles[:bars]) != old_digest:
            raise ValueError("history revised or truncated; start a new explicitly versioned source")
        if old.get("family") and old.get("exam_passed"):
            context = Context(profile.tz_offset_hours, profile.day_start_hour, tuple(news))
            strategy = make_strategy(old["family"], old["params"], context)
            observer = MarketObserver(quality=quality)
            costs = profile.costs
            if profile.news_multiplier > 1:
                costs = costs.with_news([e.ts for e in news if e.impact >= 2], profile.news_multiplier, profile.news_window_s)
            trades = simulate_detail(candles, lambda h: strategy.signal(symbol, h, observer), bars, None, costs)
            adjusted = drift_adjusted_r(trades, candles, bars)
            evidence = {"trades": len(trades), "expectancy_r": expectancy([t.r for t in trades]),
                        "adjusted_r": expectancy(adjusted), "start": candles[bars].ts,
                        "end": candles[-1].ts, "status": "forward_observation_only"}
            db.execute("INSERT OR IGNORE INTO forward_evidence VALUES(?,?,?)",
                       (ident, digest, canonical(evidence)))
    analysis = analyze_symbol(symbol, candles, AccountState(equity), QuorumConfig(), profile=profile, news=news)
    evidence = {"source": spec["source"], "family": analysis.strategy, "params": analysis.params,
                "exam_passed": analysis.exam_passed, "exam": [asdict(v) for v in analysis.exam],
                "candidates": [asdict(c) for c in analysis.lab.candidates] if analysis.lab else [],
                "reason": analysis.decision.reason, "status": "research_only", "orders_enabled": False}
    db.execute("INSERT INTO research(symbol,policy,digest,bars,cutoff,created,evidence) VALUES(?,?,?,?,?,?,?)",
               (symbol, policy, digest, len(candles), candles[-1].ts, now, canonical(evidence)))
    return "recorded"


def cycle(db, manifest, root):
    equity = manifest.get("equity", 1000)
    if not math.isfinite(equity) or equity <= 0:
        raise ValueError("invalid research equity")
    for spec in manifest["markets"]:
        try:
            with db:
                status = run_market(db, spec, root, equity)
            print(spec["symbol"], status, flush=True)
        except Exception as exc:
            with db:
                db.execute("INSERT INTO errors VALUES(?,?,?)",
                           (int(time.time()), str(spec.get("symbol", "?")), type(exc).__name__ + ": " + str(exc)))
            print(spec.get("symbol", "?"), "research blocked:", type(exc).__name__, flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--db", default="quorum.sqlite3")
    parser.add_argument("--interval", type=int, default=3600)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args(argv)
    if args.interval < 60:
        parser.error("interval must be at least 60 seconds")
    db = connect(args.db)
    try:
        while True:
            manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
            cycle(db, manifest, args.manifest.resolve().parent)
            if args.once:
                return 0
            time.sleep(args.interval)
    except KeyboardInterrupt:
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
