"""Measured correlations of aligned closed-bar returns; no account aggregation."""
import json
import math
from statistics import mean


def aligned_correlation(a,b):
    if a["timeframe_s"]!=b["timeframe_s"]:
        return None,0
    tf=a["timeframe_s"]
    def returns(e):
        bars=e["candles"]
        return {y["ts"]:math.log(y["close"]/x["close"]) for x,y in zip(bars,bars[1:])
                if y["ts"]-x["ts"]==tf and x["close"]>0 and y["close"]>0}
    x,y=returns(a),returns(b)
    keys=sorted(set(x)&set(y))
    if len(keys)<30:
        return None,len(keys)
    u,v=[x[k] for k in keys],[y[k] for k in keys]
    um,vm=mean(u),mean(v)
    uu=sum((z-um)**2 for z in u)
    vv=sum((z-vm)**2 for z in v)
    if uu<=0 or vv<=0:
        return None,len(keys)
    corr=sum((i-um)*(j-vm) for i,j in zip(u,v))/math.sqrt(uu*vv)
    return max(-1,min(1,corr)),len(keys)


def correlation_rows(db,now):
    observations=db.execute("SELECT symbol,evidence FROM market_observations ORDER BY observed DESC LIMIT 100").fetchall()
    latest={}
    for symbol,raw in observations:
        e=json.loads(raw)
        if symbol not in latest and 0<=now-e["last_closed"]<=max(900,3*e["timeframe_s"]):
            latest[symbol]=e
    rows=[]
    keys=sorted(latest)
    for i,a in enumerate(keys):
        for b in keys[i+1:]:
            x,y=latest[a],latest[b]
            corr,count=aligned_correlation(x,y)
            rows.append([a,b,x["source"],y["source"],count,
                         round(corr,4) if corr is not None else "Unavailable"])
    return {"columns":["market A","market B","source A","source B","aligned returns","correlation"],"rows":rows}
