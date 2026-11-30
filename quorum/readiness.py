"""Evidence-only local release checklist. Does not grant order or deployment permission."""
from __future__ import annotations
import argparse
import json
import math
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from .instruments import Instrument
from .scheduler import manifest_at

REQUIRED_MARKETS=("EURUSD","GBPUSD","USDJPY","AUDUSD","USDCAD","USDCHF","NZDUSD","XAUUSD","XAGUSD",
                  "STEP_INDEX","VOLATILITY_10","VOLATILITY_25","VOLATILITY_50","VOLATILITY_75",
                  "VOLATILITY_100","BTCUSD","ETHUSD","LTCUSD","XRPUSD","US30","NAS100","SPX500")
MIN_HISTORY_BARS=10000


def inspect(db,manifest,now):
    specs={s["symbol"]:s for s in manifest["markets"]}
    coverage=[]
    for symbol in sorted(set(REQUIRED_MARKETS)|set(specs)):
        spec=specs.get(symbol)
        observations=db.execute("SELECT observed,evidence FROM market_observations WHERE symbol=? ORDER BY observed DESC",(symbol,)).fetchall()
        source=spec["source"] if spec else None
        row=next(((observed,json.loads(raw)) for observed,raw in observations
                   if json.loads(raw).get("source")==source and json.loads(raw).get("timeframe_s")==spec.get("timeframe_s")),None) if spec else None
        bars=0
        if row:
            # Join observation to its exact policy checkpoint; older source lineages cannot qualify.
            q=db.execute("""SELECT d.bars FROM dataset_checkpoint d JOIN market_observations m
                ON d.symbol=m.symbol AND d.policy=m.policy WHERE m.symbol=? AND m.observed=? 
                AND json_extract(m.evidence,'$.source')=? AND json_extract(m.evidence,'$.timeframe_s')=?
                ORDER BY d.cutoff DESC LIMIT 1""",(symbol,row[0],source,spec.get("timeframe_s"))).fetchone()
            bars=q[0] if q else 0
        fresh=bool(row and 0<=now-row[1]["last_closed"]<=spec.get("max_age_s",max(900,3*spec["timeframe_s"])))
        coverage.append({"symbol":symbol,"configured":bool(spec),"source":source,"bars":bars,
                         "fresh":fresh,"history_screen_pass":bars>=MIN_HISTORY_BARS})
    broker=[]
    for spec in specs.values():
        if spec.get("provider") not in ("deriv_mt5","exness_mt5"):
            continue
        row=db.execute("SELECT evidence FROM instrument_observations WHERE symbol=? AND source=? ORDER BY observed DESC LIMIT 1",
                       (spec["symbol"],spec["source"])).fetchone()
        confirmed=False
        if row:
            try:
                inst=Instrument(**json.loads(row[0]))
                inst.validate(now)
                confirmed=inst.symbol==spec["symbol"]
            except (ValueError,TypeError):
                pass
        broker.append({"symbol":spec["symbol"],"source":spec["source"],"fresh_terminal_metadata":confirmed,
                       "broker_costs_independently_verified":False})
    forward=db.execute("SELECT count(DISTINCT candidate_id) FROM forward_evidence WHERE json_extract(evidence,'$.prospective')=1 AND json_extract(evidence,'$.trades')>=30").fetchone()[0]
    trials=db.execute("SELECT result FROM learning_trials WHERE result IS NOT NULL").fetchall()
    outcomes=[json.loads(x[0]) for x in trials]
    # A completed window is not a statistically established edge; overlapping windows are not independent.
    return {"orders_enabled":False,"production_ready":False,"coverage":coverage,"broker":broker,
            "prospective_completed_candidates":forward,"adaptive_comparisons":len(outcomes),
            "adaptive_better_windows":sum(x["outcome"]=="adaptive_better" for x in outcomes),
            "data_integrity":db.execute("PRAGMA quick_check").fetchall()==[("ok",)],
            "release_blockers":["independent real broker fee/financing verification",
                "adequate nonoverlapping prospective learning evidence and statistical review",
                "long-duration Windows host/restore drills and full UI acceptance",
                "independent security review and owner release approval"]}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest",type=Path)
    p.add_argument("--db",type=Path,default=Path("quorum.sqlite3"))
    a=p.parse_args(argv)
    doc=manifest_at(a.manifest)
    with closing(sqlite3.connect(a.db.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        report=inspect(db,doc,int(time.time()))
    print(json.dumps(report,indent=2,allow_nan=False))
    return 0 if report["production_ready"] else 2


if __name__=="__main__":
    raise SystemExit(main())
