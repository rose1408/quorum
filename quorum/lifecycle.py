"""Persistent candidate lifecycle and matched-window research champion comparisons."""
from __future__ import annotations

import json
from .agents import MarketObserver,make_strategy
from .agents.strategy_analyst import Context
from .paper import new_account,advance,marked_equity
from .provenance import prospective_start

MATCH_BARS=1000
MIN_TRADES=20


def encode(obj):
    return json.dumps(obj,sort_keys=True,allow_nan=False)


def run_lifecycle(db,symbol,policy,candles,profile,news,equity,now):
    context=Context(profile.tz_offset_hours,profile.day_start_hour,tuple(news))
    costs=profile.costs
    if profile.news_multiplier>1:
        costs=costs.with_news([e.ts for e in news if e.impact>=2],profile.news_multiplier,profile.news_window_s)
    records=db.execute("SELECT id,bars,evidence,created FROM research WHERE symbol=? AND policy=? ORDER BY id",
                       (symbol,policy)).fetchall()
    qualified=[]
    for ident,bars,raw,created in records:
        e=json.loads(raw)
        if not e.get("exam_passed") or not e.get("family"):
            continue
        suspended=bool(db.execute("SELECT 1 FROM suspended_candidates WHERE candidate_id=?",(ident,)).fetchone())
        def signal_for(e):
            strategy=make_strategy(e["family"],e["params"],context)
            observer=MarketObserver()
            return lambda h:strategy.signal(symbol,h,observer)
        signal=signal_for(e)
        row=db.execute("SELECT state FROM virtual_accounts WHERE candidate_id=?",(ident,)).fetchone()
        start=prospective_start(candles,bars,created)
        if start>=len(candles):
            continue
        state=json.loads(row[0]) if row else new_account(equity,start)
        if suspended:
            state["halt"]=True
            state["pending"]=None
        baseline=next((v["metrics"]["expectancy_r"] for v in e.get("exam",[]) if v["agent"]=="validator" and v.get("metrics")),None)
        for trade in advance(state,candles,signal,costs,baseline=baseline):
            db.execute("INSERT OR IGNORE INTO virtual_trades VALUES(?,?,?,?)",(ident,trade["opened"],trade["closed"],encode(trade)))
        db.execute("INSERT OR REPLACE INTO virtual_accounts VALUES(?,?)",(ident,encode(state)))
        if state["halt"] or suspended:
            db.execute("INSERT OR IGNORE INTO suspended_candidates VALUES(?,?,?)",(ident,now,"virtual paper drift or drawdown"))
            continue
        forward=db.execute("SELECT evidence FROM forward_evidence WHERE candidate_id=? ORDER BY rowid DESC LIMIT 1",(ident,)).fetchone()
        if forward and json.loads(forward[0]).get("prospective") and json.loads(forward[0]).get("status")=="candidate_for_review":
            qualified.append((ident,bars,e,signal_for))
    row=db.execute("SELECT candidate_id FROM research_champions WHERE symbol=? AND policy=?",(symbol,policy)).fetchone()
    champ=next((x for x in qualified if row and x[0]==row[0]),None)
    if not champ:
        if row:
            db.execute("DELETE FROM research_champions WHERE symbol=? AND policy=?",(symbol,policy))
        if not qualified:
            return
        champ=qualified[0]
        db.execute("INSERT INTO research_champions VALUES(?,?,?,?)",(symbol,policy,champ[0],now))
        # Research ranking only; first qualified candidate is an observation baseline.
    for challenger in qualified:
        if challenger[0]==champ[0]:
            continue
        # Only compare after both candidates have been frozen AND qualified.
        def qualified_at(ident):
            r=db.execute("SELECT evidence FROM forward_evidence WHERE candidate_id=? ORDER BY rowid DESC LIMIT 1",(ident,)).fetchone()
            return json.loads(r[0])["observed_at"]
        earliest=max(qualified_at(champ[0]),qualified_at(challenger[0]))
        start=next((i for i in range(max(champ[1],challenger[1]),len(candles)) if candles[i].ts>earliest),len(candles))
        end=start+MATCH_BARS
        if end>len(candles):
            continue
        if db.execute("SELECT 1 FROM comparisons WHERE champion=? AND challenger=?",(champ[0],challenger[0])).fetchone():
            continue
        results=[]
        for c in (champ,challenger):
            state=new_account(equity,start)
            advance(state,candles,c[3](c[2]),costs,end=end)
            results.append({"candidate":c[0],"trades":state["closed"],"return":marked_equity(state,candles[end-1],costs)/equity-1,
                            "drawdown":state["drawdown"],"halt":state["halt"]})
        a,b=results
        wins=(min(a["trades"],b["trades"])>=MIN_TRADES and not b["halt"] and b["return"]>0
              and b["return"]>a["return"]+.005 and b["drawdown"]<=a["drawdown"])
        evidence={"start":candles[start].ts,"end":candles[end-1].ts,"results":results,
                  "status":"challenger_for_review" if wins else "not_qualified","orders_enabled":False}
        db.execute("INSERT INTO comparisons VALUES(?,?,?)",(champ[0],challenger[0],encode(evidence)))
        # No automated operational promotion; persist comparison for human review.
