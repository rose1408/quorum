"""Public feed connectivity and historical replay smoke check, not prospective evidence."""
from __future__ import annotations
import argparse
import json
import tempfile
import time
from pathlib import Path
from .providers import collect
from .data import load_candles
from .learning import connect,run_market
from .feed_bridge import ingest


def verify(provider):
    # Fixed, explicitly hypothetical cost assumptions solely for a connectivity/replay check.
    symbol,profile,spread=("BTCUSD","crypto",10.0) if provider=="kraken_spot" else ("STEP_INDEX","step",.3)
    spec=dict(provider=provider,source=provider,symbol=symbol,profile=profile,timeframe_s=300,
              csv=f"research-data/{provider}/{symbol}-300.csv",utc_offset=0,
              costs=dict(spread=spread,slippage=0,fee=0,overnight_pct=0))
    if provider=="deriv_public":
        spec.update(provider_symbol="stpRNG",count=1000)
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder)
        count=collect(spec,root)
        candles=load_candles(str(root/spec["csv"]))
        if count<600:
            raise ValueError("insufficient real closed candles for smoke replay")
        # Replay chronological prefixes from one downloaded historical dataset.
        # No actual future observations or verified cost/edge claims.
        cut=len(candles)//2
        historical={k:v for k,v in spec.items() if k!="provider"}
        historical["csv"]="replay.csv"
        db=connect(root/"smoke.sqlite3")
        try:
            for chunk in (candles[:cut],candles[cut:]):
                rows=[dict(epoch=c.ts,open=c.open,high=c.high,low=c.low,close=c.close) for c in chunk]
                ingest({"timeframe_seconds":300,"candles":rows},root/"replay.csv",300)
                with db:
                    run_market(db,historical,root,1000)
            stats={t:db.execute("SELECT count(*) FROM "+t).fetchone()[0] for t in ("research","forward_evidence","virtual_trades")}
            print(json.dumps(dict(provider=provider,closed_candles=count,replay=stats,
                                  prospective_verified=False,costs_verified=False,orders_enabled=False)),flush=True)
        finally:
            db.close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("provider",choices=["kraken_spot","deriv_public"])
    a=p.parse_args()
    try:
        verify(a.provider)
    except Exception as exc:
        print("PUBLIC CHECK BLOCKED:",a.provider,type(exc).__name__,flush=True)
        raise SystemExit(1)


if __name__=="__main__":
    main()
