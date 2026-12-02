"""Prospective comparison of adaptive search with a static full-grid control."""
from __future__ import annotations
import json
from .agents import MarketObserver,make_strategy
from .agents.strategy_analyst import Context
from .paper import new_account,advance,marked_equity
from .provenance import prospective_start


def evaluate_trials(db,symbol,policy,candles,profile,news,equity,now):
    rows=db.execute("""SELECT t.candidate_id,t.created,t.bars,t.evidence
        FROM learning_trials t JOIN research r ON r.id=t.candidate_id
        WHERE r.symbol=? AND r.policy=? AND t.result IS NULL""",(symbol,policy)).fetchall()
    context=Context(profile.tz_offset_hours,profile.day_start_hour,tuple(news))
    costs=profile.costs
    if profile.news_multiplier>1:
        costs=costs.with_news([e.ts for e in news if e.impact>=2],profile.news_multiplier,profile.news_window_s)
    for ident,created,bars,raw in rows:
        trial=json.loads(raw)
        start=prospective_start(candles,bars,created)
        end=start+trial["window_bars"]
        if end>len(candles):
            continue
        results={}
        for key in ("adaptive","control"):
            arm=trial[key]
            state=new_account(equity,start)
            if arm["exam_passed"] and arm["family"]:
                strategy=make_strategy(arm["family"],arm["params"],context)
                observer=MarketObserver()
                advance(state,candles,lambda h:strategy.signal(symbol,h,observer),costs,end=end)
            results[key]={"return":marked_equity(state,candles[end-1],costs)/equity-1,
                          "closed_trades":state["closed"],"drawdown":state["drawdown"],"halt":state["halt"]}
        a,b=results["adaptive"],results["control"]
        enough=min(a["closed_trades"],b["closed_trades"])>=trial["minimum_closed_trades"]
        # Single-window comparison is descriptive only; it cannot establish a learning edge.
        outcome="insufficient_trades" if not enough else ("adaptive_better" if
                    not a["halt"] and a["return"]>b["return"] and a["drawdown"]<=b["drawdown"]
                    else "adaptive_not_better")
        result={"start":candles[start].ts,"end":candles[end-1].ts,"observed_at":now,"prospective":True,
                "results":results,"outcome":outcome,"orders_enabled":False}
        db.execute("UPDATE learning_trials SET result=? WHERE candidate_id=? AND result IS NULL",
                   (json.dumps(result,allow_nan=False,sort_keys=True),ident))
