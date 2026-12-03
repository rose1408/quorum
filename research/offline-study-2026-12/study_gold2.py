"""Pre-registered second gold study (written before results). Seasonality and slow trend ideas, XAUUSD M15 MT5 export (true UTC).
Selection happens on DEV only (2018-21); VAL (2022-23) and HOLD (2024-26) are never used to choose anything.
Variants (9): A_long_top2h / A_short_bottom2h (the two hours with the best / worst DEV mean return, traded every day, hour open to hour close);
B_mom5 / B_mom20 / B_rev5_control (sign of the previous 5 / 20 daily returns, hold the next UTC day open to close);
D_long_best_dow / D_short_worst_dow (weekday chosen on DEV, hold open to close);
E_asia_long (00:00-07:00 UTC) and E_us_long (13:00-21:00 UTC), one trade a day.
Costs per round trip: 0.40 USD/oz base, 1.00 stress. Candidate: net mean > 0 in DEV, VAL and HOLD, DEV+VAL t > 2.7 (9 variants), and positive under stress in HOLD."""
import json, math, datetime as dt
from load import load
UTC=dt.timezone.utc
rows=load("data/XAUUSD_M15.csv")
by={}
for r in rows:
    d=dt.datetime.fromtimestamp(r[0],UTC); by.setdefault(d.date(),[]).append((d,r))
def seg(day,h0,h1):
    b=[x for x in by[day] if h0<=x[0].hour<h1]
    need=(h1-h0)*4
    if h1-h0==24:
        return (b[0][1][1],b[-1][1][4]) if len(b)>=60 else None   # a full UTC day: the daily break leaves it short of 96 bars
    if len(b)!=need: return None
    ts=[x[1][0] for x in b]
    if any(ts[i+1]-ts[i]!=900 for i in range(len(ts)-1)): return None
    return b[0][1][1], b[-1][1][4]   # entry at first open, exit at last close
def split(day): return "DEV" if day.year<=2021 else "VAL" if day.year<=2023 else "HOLD"
def stats(v):
    n=len(v)
    if n<3:return {"n":n}
    m=sum(v)/n;sd=math.sqrt(sum((a-m)**2 for a in v)/(n-1))
    return {"n":n,"mean":round(m,3),"t":round(m/(sd/math.sqrt(n)),2) if sd else 0,"win":round(sum(1 for a in v if a>0)/n,3)}
days=sorted(by)
# A: hour effect chosen on DEV
hour={h:[] for h in range(24)}
for d in days:
    if split(d)!="DEV":continue
    for h in range(24):
        s=seg(d,h,h+1)
        if s: hour[h].append(s[1]-s[0])
hs={h:stats(v) for h,v in hour.items() if len(v)>200}
top=sorted(hs,key=lambda h:-hs[h]["t"])[:2]; bot=sorted(hs,key=lambda h:hs[h]["t"])[:2]
# D: weekday chosen on DEV
dow={k:[] for k in range(5)}
for d in days:
    if split(d)=="DEV" and d.weekday()<5:
        s=seg(d,0,24)
        if s: dow[d.weekday()].append(s[1]-s[0])
ds={k:stats(v) for k,v in dow.items() if len(v)>50}
bestd=max(ds,key=lambda k:ds[k]["t"]); worstd=min(ds,key=lambda k:ds[k]["t"])
# daily closes for momentum
dc={}
for d in days:
    s=seg(d,0,24)
    if s: dc[d]=s
dk=sorted(dc)
def mom(N,side):
    out=[]
    for i in range(N+1,len(dk)):
        d=dk[i]
        if (d-dk[i-1]).days>4: continue
        r=dc[dk[i-1]][1]/dc[dk[i-1-N]][1]-1
        if r==0: continue
        s=(1 if r>0 else -1)*side
        out.append((d,(dc[d][1]-dc[d][0])*s))
    return out
def hourtrades(hs_,side):
    out=[]
    for d in days:
        for h in hs_:
            s=seg(d,h,h+1)
            if s: out.append((d,(s[1]-s[0])*side))
    return out
def sess(h0,h1):
    return [(d,s[1]-s[0]) for d in days if (s:=seg(d,h0,h1))]
def dowtrades(k,side):
    return [(d,(dc[d][1]-dc[d][0])*side) for d in dk if d.weekday()==k]
V={"A_long_top2h":hourtrades(top,1),"A_short_bottom2h":hourtrades(bot,-1),"B_mom5":mom(5,1),"B_mom20":mom(20,1),"B_rev5_control":mom(5,-1),
   "D_long_best_dow":dowtrades(bestd,1),"D_short_worst_dow":dowtrades(worstd,-1),"E_asia_long":sess(0,7),"E_us_long":sess(13,21)}
res={"chosen_on_DEV":{"top_hours":top,"bottom_hours":bot,"best_weekday":bestd,"worst_weekday":worstd}}
for k,tr in V.items():
    for cn,c in (("gross",0),("base",0.4),("stress",1.0)):
        g={}
        for d,p in tr: g.setdefault(split(d),[]).append(p-c)
        r={s:stats(v) for s,v in g.items()}; r["DEV+VAL"]=stats(g.get("DEV",[])+g.get("VAL",[]))
        res[f"{k}_{cn}"]=r
json.dump(res,open("results_gold2.json","w"),indent=1)
print(res["chosen_on_DEV"])
for k in V:
    for cn in ("gross","base"):
        d=res[f"{k}_{cn}"];print((k+"_"+cn).ljust(28),' | '.join(f"{s}:{d.get(s,{}).get('n')},{d.get(s,{}).get('mean')},t{d.get(s,{}).get('t')}" for s in ("DEV","VAL","HOLD","DEV+VAL")))
