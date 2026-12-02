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
from .adaptation import choose_grids, prior_observations
from .agents.strategy_lab import DEFAULT_GRIDS
from .provenance import prospective_start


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
        CREATE TABLE IF NOT EXISTS paper_outcomes (
            symbol TEXT NOT NULL, candidate_id INTEGER NOT NULL, trade_id TEXT NOT NULL,
            closed INTEGER NOT NULL, net_r REAL NOT NULL, slippage_r REAL NOT NULL,
            PRIMARY KEY(symbol,candidate_id,trade_id));
        CREATE TABLE IF NOT EXISTS dataset_checkpoint (
            symbol TEXT NOT NULL, policy TEXT NOT NULL, bars INTEGER NOT NULL, digest TEXT NOT NULL,
            cutoff INTEGER NOT NULL, news TEXT NOT NULL, PRIMARY KEY(symbol,policy));
        CREATE TABLE IF NOT EXISTS worker_status (
            symbol TEXT PRIMARY KEY, updated INTEGER NOT NULL, state TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS suspended_candidates (
            candidate_id INTEGER PRIMARY KEY, created INTEGER NOT NULL, reason TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS instrument_observations (
            symbol TEXT NOT NULL, source TEXT NOT NULL, observed INTEGER NOT NULL, evidence TEXT NOT NULL,
            PRIMARY KEY(symbol,source,observed));
        CREATE TABLE IF NOT EXISTS virtual_accounts (candidate_id INTEGER PRIMARY KEY,state TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS virtual_trades (candidate_id INTEGER NOT NULL,opened INTEGER NOT NULL,closed INTEGER NOT NULL,
            evidence TEXT NOT NULL,PRIMARY KEY(candidate_id,opened,closed));
        CREATE TABLE IF NOT EXISTS research_champions (symbol TEXT NOT NULL,policy TEXT NOT NULL,candidate_id INTEGER NOT NULL,
            created INTEGER NOT NULL,PRIMARY KEY(symbol,policy));
        CREATE TABLE IF NOT EXISTS comparisons (champion INTEGER NOT NULL,challenger INTEGER NOT NULL,evidence TEXT NOT NULL,
            PRIMARY KEY(champion,challenger));
        CREATE TABLE IF NOT EXISTS market_observations (
            symbol TEXT NOT NULL, policy TEXT NOT NULL, observed INTEGER NOT NULL, evidence TEXT NOT NULL,
            PRIMARY KEY(symbol,policy));
        CREATE TABLE IF NOT EXISTS monetary_estimates (
            candidate_id INTEGER PRIMARY KEY,evidence TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS paper_provenance (
            symbol TEXT NOT NULL,candidate_id INTEGER NOT NULL,trade_id TEXT NOT NULL,opened INTEGER NOT NULL,
            PRIMARY KEY(symbol,candidate_id,trade_id));
        CREATE INDEX IF NOT EXISTS research_lineage ON research(symbol,policy,id);
        CREATE INDEX IF NOT EXISTS paper_candidate_closed ON paper_outcomes(candidate_id,closed);
        CREATE TABLE IF NOT EXISTS learning_trials (
            candidate_id INTEGER PRIMARY KEY, created INTEGER NOT NULL, bars INTEGER NOT NULL,
            evidence TEXT NOT NULL, result TEXT);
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
    real_clock = now is None
    now = int(time.time()) if real_clock else now
    symbol = spec["symbol"]
    if not isinstance(equity,(int,float)) or isinstance(equity,bool) or not math.isfinite(equity) or equity<=0:
        raise ValueError("invalid research equity")
    profile = profile_from(spec)
    instrument = None
    if spec.get("provider") in ("deriv_public","deriv_mt5","exness_mt5"):
        from .native_feeds import collect_native
        _, instrument = collect_native(spec, root, now=now)
        if instrument is not None:
            db.execute("INSERT OR IGNORE INTO instrument_observations VALUES(?,?,?,?)",
                       (symbol,spec["source"],instrument.observed_at,canonical(asdict(instrument))))
    elif spec.get("provider"):
        from .providers import collect
        collect(spec, root, now=now)
    candles = load_candles(str(root / spec["csv"]), spec.get("utc_offset", 0))
    if not candles or infer_timeframe(candles) != profile.timeframe_s:
        raise ValueError("missing candles or wrong timeframe")
    if candles[-1].ts + profile.timeframe_s > now:
        raise ValueError("last candle not closed")
    if len(candles) < 300:
        raise ValueError("at least 300 candles required for research")
    max_age = spec.get("max_age_s")
    if max_age is not None and (not isinstance(max_age, int) or max_age < profile.timeframe_s):
        raise ValueError("invalid max_age_s")
    if max_age is not None and now - (candles[-1].ts + profile.timeframe_s) > max_age:
        raise ValueError("stale dataset")
    news = load_news(str(root / spec["news"]), utc_offset_hours=spec.get("news_utc_offset", 0)) if spec.get("news") else ()
    news = tuple(sorted((e for e in news if e.ts <= candles[-1].ts + profile.timeframe_s), key=lambda e: e.ts))
    quality = DataQualityAgent(session_market=profile.session_market,
                               news_times=tuple(e.ts for e in news if e.impact >= 2) if profile.news_multiplier > 1 else (),
                               news_window_s=profile.news_window_s)
    result = quality.check(candles)
    if not result.ok:
        raise ValueError("; ".join(result.issues))
    # Calendar provenance must be versioned separately; past release revisions
    # cannot silently alter forward evidence. Keep only known historical events.
    news = tuple(e for e in news if e.ts <= candles[-1].ts + profile.timeframe_s)
    if profile.name == "xau" and not news:
        raise ValueError("XAU news profile requires a calendar")
    # Cost/context changes start a new experiment lineage.
    policy = hashlib.sha256(canonical({"spec": spec, "profile": asdict(profile), "equity": equity,
                                       "engine": "learning-v3-prospective"}).encode()).hexdigest()
    digest = fingerprint(candles)
    from .agents.flow_analyst import FlowAnalyst
    flow = FlowAnalyst().analyze(symbol,candles,MarketObserver(quality=quality))
    db.execute("INSERT OR REPLACE INTO market_observations VALUES(?,?,?,?)",
               (symbol,policy,now,canonical({"source":spec["source"],"timeframe_s":profile.timeframe_s,
                    "last_closed":candles[-1].ts+profile.timeframe_s,"flow":asdict(flow),
                    "candles":[asdict(c) for c in candles[-120:]]})))
    checkpoint = db.execute("SELECT bars,digest,cutoff,news FROM dataset_checkpoint WHERE symbol=? AND policy=?",
                            (symbol, policy)).fetchone()
    if checkpoint:
        bars, previous_digest, cutoff, prior_news = checkpoint
        if len(candles) < bars or fingerprint(candles[:bars]) != previous_digest:
            raise ValueError("history revised or truncated; version the source")
        if json.loads(prior_news) != [asdict(e) for e in news if e.ts <= cutoff]:
            raise ValueError("historical calendar revised; version the source")
        if digest == previous_digest:
            return "unchanged"
    db.execute("INSERT OR REPLACE INTO dataset_checkpoint VALUES(?,?,?,?,?,?)",
               (symbol, policy, len(candles), digest, candles[-1].ts + profile.timeframe_s,
                canonical([asdict(e) for e in news])))
    # Refuse revised histories; evaluate an earlier frozen candidate cumulatively
    # on all appended bars, not a new candidate after every candle.
    prior = db.execute("SELECT id,digest,bars,evidence FROM research WHERE symbol=? AND policy=? ORDER BY id DESC LIMIT 1",
                       (symbol, policy)).fetchone()
    if prior:
        ident, old_digest, bars, raw = prior
        old = json.loads(raw)
        if old.get("news_prefix", []) != [asdict(e) for e in news if e.ts <= old["cutoff"]]:
            raise ValueError("historical calendar revised; version the source")
        if len(candles) <= bars or fingerprint(candles[:bars]) != old_digest:
            raise ValueError("history revised or truncated; start a new explicitly versioned source")
    cohort = db.execute("SELECT id,digest,bars,evidence,created FROM research WHERE symbol=? AND policy=? ORDER BY id",
                        (symbol, policy)).fetchall()
    for ident, old_digest, bars, raw, created in cohort:
        old = json.loads(raw)
        if not (old.get("family") and old.get("exam_passed")):
            continue
        if db.execute("SELECT 1 FROM suspended_candidates WHERE candidate_id=?", (ident,)).fetchone():
            continue
        if len(candles) <= bars or fingerprint(candles[:bars]) != old_digest:
            continue
        last = db.execute("SELECT evidence FROM forward_evidence WHERE candidate_id=? ORDER BY rowid DESC LIMIT 1",
                          (ident,)).fetchone()
        if last and json.loads(last[0]).get("trades", 0) >= 30:
            continue  # freeze the first completed forward evaluation
        start=prospective_start(candles,bars,created)
        if len(candles) - start < 100:
            continue
        if old.get("family"):
            context = Context(profile.tz_offset_hours, profile.day_start_hour, tuple(news))
            strategy = make_strategy(old["family"], old["params"], context)
            observer = MarketObserver(quality=quality)
            costs = profile.costs
            if profile.news_multiplier > 1:
                costs = costs.with_news([e.ts for e in news if e.impact >= 2], profile.news_multiplier, profile.news_window_s)
            trades = simulate_detail(candles, lambda h: strategy.signal(symbol, h, observer), start, None, costs)
            # Lock the first 30 completed trades and their exact evaluation end.
            trades = trades[:30]
            end = trades[-1].exit + 1 if len(trades) == 30 else len(candles)
            adjusted = drift_adjusted_r(trades, candles, start, end)
            from .agents.skeptic import Skeptic
            verdict = Skeptic(min_trades=30).assess(adjusted)
            net = expectancy([t.r for t in trades])
            status = "collecting"
            if len(trades) >= 30:
                status = "candidate_for_review" if net > 0 and verdict.vote == Vote.APPROVE else "rejected_forward"
            evidence = {"trades": len(trades), "expectancy_r": net,
                        "adjusted_r": expectancy(adjusted), "start": candles[start].ts,
                        "prospective":True,"candidate_created":created,
                        "end": candles[end-1].ts + profile.timeframe_s, "observed_at": now,
                        "status": status, "skeptic": asdict(verdict)}
            db.execute("INSERT OR IGNORE INTO forward_evidence VALUES(?,?,?)",
                       (ident, digest, canonical(evidence)))
    from .lifecycle import run_lifecycle
    run_lifecycle(db,symbol,policy,candles,profile,news,equity,now)
    from .learning_trials import evaluate_trials
    evaluate_trials(db,symbol,policy,candles,profile,news,equity,now)
    # Retrain at most once per configured number of new bars, but continue
    # checking forward cohorts on every fresh input.
    retrain_bars = spec.get("retrain_bars", 288)
    if isinstance(retrain_bars, bool) or not isinstance(retrain_bars, int) or retrain_bars < 100:
        raise ValueError("retrain_bars must be an integer of at least 100")
    if prior and len(candles) - prior[2] < retrain_bars:
        return "forward evidence updated; retraining deferred"
    # Only use outcomes observed before the current search holdout begins.
    cutoff = candles[int(len(candles) * .6)].ts
    grids, adaptation = choose_grids(profile.grids or DEFAULT_GRIDS,
                                    prior_observations(db, symbol, policy), cutoff, len(cohort))
    analysis = analyze_symbol(symbol, candles, AccountState(equity), QuorumConfig(),
                              profile=replace(profile, grids=grids), news=news)
    evidence = {"source": spec["source"], "family": analysis.strategy, "params": analysis.params,
                "exam_passed": analysis.exam_passed, "exam": [asdict(v) for v in analysis.exam],
                "candidates": [asdict(c) for c in analysis.lab.candidates] if analysis.lab else [],
                "reason": analysis.decision.reason, "status": "research_only", "orders_enabled": False,
                "adaptation": adaptation, "holdout_start": cutoff,
                "holdout_kind": "rolling_exploratory", "monetary_sizing_verified": False,
                "engine":"learning-v3-prospective",
                "cutoff": candles[-1].ts + profile.timeframe_s,
                "news_prefix": [asdict(e) for e in news]}
    cur = db.execute("INSERT INTO research(symbol,policy,digest,bars,cutoff,created,evidence) VALUES(?,?,?,?,?,?,?)",
               (symbol, policy, digest, len(candles), candles[-1].ts + profile.timeframe_s,
                int(time.time()) if real_clock else now, canonical(evidence)))
    # Freeze an independently selected full-grid control when adaptation actually changes the search.
    # Both arms will be assessed on exactly the same future interval after creation.
    if adaptation.get("mode")=="adaptive_family_budget":
        control=analyze_symbol(symbol,candles,AccountState(equity),QuorumConfig(),
                               profile=replace(profile,grids=profile.grids or DEFAULT_GRIDS),news=news)
        def arm(a):
            return {"family":a.strategy,"params":a.params,"exam_passed":a.exam_passed}
        frozen_at=int(time.time()) if real_clock else now
        db.execute("INSERT INTO learning_trials VALUES(?,?,?,?,NULL)",
                   (cur.lastrowid,frozen_at,len(candles),canonical({"adaptive":arm(analysis),"control":arm(control),
                    "window_bars":1000,"minimum_closed_trades":20,"orders_enabled":False})))
    proposal= getattr(analysis.decision,"proposal",None)
    if instrument is not None and proposal is not None and spec.get("monetary_paper"):
        from .instruments import model_lots
        mp=spec["monetary_paper"]
        # These are owner supplied assumptions, not account state or execution permission.
        try:
            estimate=model_lots(instrument,symbol=symbol,currency=mp["currency"],now=now,equity=equity,
                risk_fraction=mp["risk_fraction"],entry=proposal.entry,stop=proposal.stop,
                adverse_price_buffer=mp["adverse_price_buffer"]+profile.costs.round_trip(proposal.ts),
                fees_per_lot=mp["fees_per_lot"],remaining_budget=mp["remaining_budget"])
        except (ValueError,KeyError,TypeError):
            estimate={"status":"blocked_invalid_monetary_inputs","orders_enabled":False}
        db.execute("INSERT INTO monetary_estimates VALUES(?,?)",(cur.lastrowid,canonical(estimate)))
    return "recorded"


def import_paper(db, path):
    """Import externally observed, closed paper trades, idempotently by trade ID.
    This is evidence, not a simulated fill or permission to trade.
    """
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    with db:
        for row in rows:
            symbol, ident, trade_id = row["symbol"], row["candidate_id"], row["trade_id"]
            opened,closed,net,slip = row["opened"],row["closed"],row["net_r"],row["slippage_r"]
            if (not isinstance(trade_id, str) or not trade_id or not isinstance(closed, int)
                    or not isinstance(opened,int) or not 0<opened<closed<=time.time()
                    or not all(math.isfinite(v) for v in (net, slip))):
                raise ValueError("invalid paper outcome")
            candidate = db.execute("SELECT cutoff,evidence,created FROM research WHERE id=? AND symbol=?", (ident, symbol)).fetchone()
            if (not candidate or opened<=max(candidate[0],candidate[2])
                    or not json.loads(candidate[1]).get("exam_passed")):
                raise ValueError("paper outcome is not linked to a qualified candidate")
            values = (symbol, ident, trade_id, closed, net, slip)
            old = db.execute("SELECT * FROM paper_outcomes WHERE symbol=? AND candidate_id=? AND trade_id=?",
                             values[:3]).fetchone()
            if old and tuple(old) != values:
                raise ValueError("paper outcome revision refused")
            provenance=db.execute("SELECT opened FROM paper_provenance WHERE symbol=? AND candidate_id=? AND trade_id=?",
                                  values[:3]).fetchone()
            if provenance and provenance[0]!=opened:
                raise ValueError("paper opening time revision refused")
            db.execute("INSERT OR IGNORE INTO paper_provenance VALUES(?,?,?,?)",(*values[:3],opened))
            db.execute("INSERT OR IGNORE INTO paper_outcomes VALUES(?,?,?,?,?,?)", values)
            if paper_status(db, ident)["halt"]:
                db.execute("INSERT OR IGNORE INTO suspended_candidates VALUES(?,?,?)",
                           (ident, int(time.time()), "paper drift threshold breached"))


def paper_status(db, candidate_id):
    rows = db.execute("SELECT p.net_r,p.slippage_r FROM paper_outcomes p JOIN paper_provenance q USING(symbol,candidate_id,trade_id) WHERE p.candidate_id=? ORDER BY p.closed DESC,p.trade_id LIMIT 30",
                      (candidate_id,)).fetchall()
    avg = expectancy([r[0] for r in rows])
    slip = expectancy([r[1] for r in rows])
    row = db.execute("SELECT evidence FROM research WHERE id=?", (candidate_id,)).fetchone()
    evidence = json.loads(row[0]) if row else {}
    baseline = next((v["metrics"]["expectancy_r"] for v in evidence.get("exam", [])
                     if v["agent"] == "validator" and v.get("metrics")), None)
    halt = len(rows) >= 10 and (slip > .2 or avg <= 0 or (baseline is not None and baseline - avg > .6))
    halt = halt or bool(db.execute("SELECT 1 FROM suspended_candidates WHERE candidate_id=?", (candidate_id,)).fetchone())
    return {"candidate_id": candidate_id, "trades": len(rows), "net_r": avg,
            "slippage_r": slip, "halt": halt, "status": "paper_evidence_only"}


def cycle(db, manifest, root):
    equity = manifest.get("equity", 1000)
    if not math.isfinite(equity) or equity <= 0:
        raise ValueError("invalid research equity")
    for spec in manifest["markets"]:
        try:
            with db:
                status = run_market(db, spec, root, equity)
            with db:
                db.execute("INSERT OR REPLACE INTO worker_status VALUES(?,?,?)",
                           (spec["symbol"], int(time.time()), status))
            print(spec["symbol"], status, flush=True)
        except Exception as exc:
            with db:
                db.execute("INSERT INTO errors VALUES(?,?,?)",
                           (int(time.time()), str(spec.get("symbol", "?")), type(exc).__name__))
                db.execute("INSERT OR REPLACE INTO worker_status VALUES(?,?,?)",
                           (str(spec.get("symbol", "?")), int(time.time()), "blocked: " + type(exc).__name__))
            print(spec.get("symbol", "?"), "research blocked:", type(exc).__name__, flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--db", default="quorum.sqlite3")
    parser.add_argument("--interval", type=int, default=3600)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--import-paper", type=Path, help="import external closed paper outcomes before research")
    parser.add_argument("--paper-status", type=int, help="show drift status for a candidate ID and exit")
    args = parser.parse_args(argv)
    if args.interval < 60:
        parser.error("interval must be at least 60 seconds")
    # Keep the legacy worker and scheduler from writing concurrently.
    from .scheduler import exclusive
    lock = exclusive(str(Path(args.db).resolve())+".writer.lock")
    lock.__enter__()
    db = None
    try:
        db = connect(args.db)
        if args.import_paper:
            import_paper(db, args.import_paper)
        if args.paper_status is not None:
            print(canonical(paper_status(db, args.paper_status)))
            return 0
        while True:
            manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
            cycle(db, manifest, args.manifest.resolve().parent)
            if args.once:
                return 0
            time.sleep(args.interval)
    except KeyboardInterrupt:
        return 0
    finally:
        if db is not None:
            db.close()
        lock.__exit__(None,None,None)


if __name__ == "__main__":
    raise SystemExit(main())
