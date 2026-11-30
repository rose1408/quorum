"""Separate virtual accounts for frozen research candidates, not broker trading."""
from __future__ import annotations

import math
from dataclasses import asdict
from .backtest import Prefix, risk_of
from .types import Side


def new_account(equity, start):
    if not math.isfinite(equity) or equity<=0:
        raise ValueError("invalid simulated equity")
    return {"initial_equity":equity,"equity":equity,"peak":equity,"drawdown":0.0,
            "next":start,"pending":None,"position":None,"closed":0,"last_r":[],"halt":False,
            "day":None,"day_equity":equity,"daily_block":False,"loss_streak":0}


def advance(state,candles,signal,costs,end=None,baseline=None):
    """Sequentially consume unseen bars. Signal on close, fill next open.
    One independent virtual account per candidate; no combined portfolio claim.
    All money is hypothetical quote-unit accounting, not broker lots.
    """
    end=len(candles) if end is None else end
    events=[]
    for i in range(state["next"],end):
        bar=candles[i]
        day=bar.ts//86400
        if state.get("day")!=day:
            state.update(day=day,day_equity=state["equity"],daily_block=False)
        pos=state["position"]
        if not pos and state["pending"] and (state["halt"] or state["daily_block"]):
            state["pending"]=None
        if not pos and state["pending"] and not state["halt"]:
            p=state["pending"]
            state["pending"]=None
            side=1 if p["side"]=="long" else -1
            risk=side*(bar.open-p["stop"])
            reward=side*(p["target"]-bar.open) if p["target"] is not None else None
            if risk>0 and (reward is None or reward>0) and (p["exit_ts"] is None or bar.ts<p["exit_ts"]):
                # Conservative round-trip estimate; no guarantee against gaps.
                base=max(costs.round_trip(bar.ts), (costs.spread+2*costs.slippage)*costs.news_multiplier+costs.fee)
                if costs.overnight_pct and p["exit_ts"] is None:
                    state["next"]=i+1
                    continue  # unknown financing horizon
                financing=costs.holding_cost(bar.open,max(0,(p["exit_ts"] or bar.ts)-bar.ts))
                budget=min(.01*state["equity"],max(0,state["equity"]-.97*state["day_equity"]))
                size=min(budget/(risk+base+financing), state["equity"]/bar.open)
                if size>0:
                    pos={"entry":bar.open,"stop":p["stop"],"target":p["target"],"exit_ts":p["exit_ts"],
                         "side":side,"size":size,"risk":risk,"base":base,"time":bar.ts}
                    state["position"]=pos
        if pos:
            side=pos["side"]
            price=None
            if pos["exit_ts"] is not None and bar.ts>=pos["exit_ts"]:
                price=bar.open
            elif side==1 and bar.low<=pos["stop"]:
                price=min(bar.open,pos["stop"])
            elif side==-1 and bar.high>=pos["stop"]:
                price=max(bar.open,pos["stop"])
            elif pos["target"] is not None and ((side==1 and bar.high>=pos["target"]) or
                                                (side==-1 and bar.low<=pos["target"])):
                price=pos["target"]
            if price is not None:
                cost=pos["base"]+costs.holding_cost(pos["entry"],bar.ts-pos["time"])
                move=side*(price-pos["entry"])-cost
                pnl=move*pos["size"]
                state["equity"]+=pnl
                state["peak"]=max(state["peak"],state["equity"])
                state["drawdown"]=max(state["drawdown"],1-state["equity"]/state["peak"])
                net_r=move/pos["risk"]
                state["closed"]+=1
                state["loss_streak"]=state.get("loss_streak",0)+1 if pnl<0 else 0
                state["last_r"]=(state["last_r"]+[net_r])[-30:]
                events.append({"opened":pos["time"],"closed":bar.ts,"entry":pos["entry"],"exit":price,
                               "size":pos["size"],"side":side,"pnl":pnl,"net_r":net_r,
                               "equity":state["equity"],"kind":"simulated"})
                state["position"]=None
        # Mark open positions too; close-only equity understates drawdown.
        marked=marked_equity(state,bar,costs)
        state["peak"]=max(state["peak"],marked)
        state["drawdown"]=max(state["drawdown"],1-marked/state["peak"])
        if marked<=.97*state["day_equity"]:
            state["daily_block"]=True
        if marked<=0 or state["drawdown"]>=.10 or state.get("loss_streak",0)>=4:
            state["halt"]=True
        if baseline is not None and len(state["last_r"])>=10:
            avg=sum(state["last_r"])/len(state["last_r"])
            if avg<=0 or baseline-avg>.6:
                state["halt"]=True
        if not state["position"] and not state["halt"] and not state["daily_block"]:
            p=signal(Prefix(candles,i+1))
            if p is not None and math.isfinite(risk_of(p)) and risk_of(p)>0:
                state["pending"]={**asdict(p),"side":p.side.value}
        state["next"]=i+1
    return events


def marked_equity(state, candle, costs):
    p=state["position"]
    if not p:
        return state["equity"]
    move=p["side"]*(candle.close-p["entry"])-p["base"]-costs.holding_cost(p["entry"],candle.ts-p["time"])
    return state["equity"]+p["size"]*move
