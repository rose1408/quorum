"""Follow-up to study_gold2 (the only extra variant, declared before running): F_long_23_02 = buy the 23:00 UTC open, sell the 01:45 close (12 bars, one cost),
the block formed by the two DEV-selected hours 23 and 01 plus the hour between. No parameter tuned. Same costs and splits; the variant count is now 10 so the DEV+VAL t bar is 2.8."""
import json, math, datetime as dt
from load import load
UTC=dt.timezone.utc
rows=load("data/XAUUSD_M15.csv"); idx={r[0]:r for r in rows}
def split(y): return "DEV" if y<=2021 else "VAL" if y<=2023 else "HOLD"
def stats(v):
    n=len(v)
    if n<3:return {"n":n}
    m=sum(v)/n;sd=math.sqrt(sum((a-m)**2 for a in v)/(n-1))
    return {"n":n,"mean":round(m,3),"t":round(m/(sd/math.sqrt(n)),2) if sd else 0,"win":round(sum(1 for a in v if a>0)/n,3)}
tr=[]
for ts,r in idx.items():
    d=dt.datetime.fromtimestamp(ts,UTC)
    if d.hour==23 and d.minute==0 and d.weekday()<4:   # Mon-Thu nights: Friday night would span the weekend
        seq=[ts+900*i for i in range(12)]
        if all(t in idx for t in seq): tr.append((d.year,idx[seq[-1]][4]-r[1]))
res={}
for cn,c in (("gross",0),("base",0.4),("stress",1.0)):
    g={}
    for y,p in tr: g.setdefault(split(y),[]).append(p-c)
    r={s:stats(v) for s,v in g.items()}; r["DEV+VAL"]=stats(g.get("DEV",[])+g.get("VAL",[])); res[cn]=r
    print(cn.ljust(7),' | '.join(f"{s}:{r.get(s,{}).get('n')},{r.get(s,{}).get('mean')},t{r.get(s,{}).get('t')}" for s in ("DEV","VAL","HOLD","DEV+VAL")))
yr={}
for y,p in tr: yr.setdefault(y,[]).append(p-0.4)
res["by_year_base"]={y:stats(v) for y,v in sorted(yr.items())}
print({y:(s["n"],s["mean"]) for y,s in res["by_year_base"].items()})
json.dump(res,open("results_gold2b.json","w"),indent=1)
