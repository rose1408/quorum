"""Pre-registered multi-hour test suggested by the market profile (variance ratio at 12 hours: gold >1 in 8 of 9 years, US30 <1 in 7 of 9).
Fixed before results: signal = sign of the return over the previous N bars (inside one session chain); entry at next open; time exit after H bars;
no stop (the hold is the risk limit); one position at a time; M15 bars.
Variants: G_cont_N24_H24, G_cont_N48_H24 (gold continue), U_fade_N24_H24, U_fade_N48_H24 (US30 fade) and the reversed controls.
Costs per round trip: gold 0.40 USD/oz (stress 1.0), US30 3.0 points (stress 6.0). Splits by year: DEV 2018-21, VAL 2022-23, HOLD 2024-26.
Candidate: net mean > 0 in all three splits and DEV+VAL pooled t > 2.5 (8 variants tested)."""
import json, math, datetime as dt
from load import load
UTC=dt.timezone.utc
def chains(rows,tf=900):
    run=[0];out=[]
    for i in range(1,len(rows)):
        if rows[i][0]-rows[i-1][0]<=3*tf: run.append(i)
        else: out.append(run);run=[i]
    out.append(run);return out
def trades(rows,N,H,side,cost):
    out=[]
    for ch in chains(rows):
        i=ch[0]+N
        while i+1+H<=ch[-1]:
            r=rows[i][4]/rows[i-N][4]-1
            if r==0: i+=1; continue
            s=(1 if r>0 else -1)*side
            e=rows[i+1][1]; x=rows[i+1+H-1][4]
            out.append((rows[i][0],(x-e)*s-cost,(x/e-1)*s*1e4))
            i+=H+1
    return out
def stats(v):
    n=len(v)
    if n<3:return {"n":n}
    m=sum(v)/n;sd=math.sqrt(sum((a-m)**2 for a in v)/(n-1))
    return {"n":n,"mean":round(m,3),"t":round(m/(sd/math.sqrt(n)),2) if sd else 0,"total":round(sum(v),1),"win":round(sum(1 for a in v if a>0)/n,3)}
def sp(ts):
    y=dt.datetime.fromtimestamp(ts,UTC).year; return "DEV" if y<=2021 else "VAL" if y<=2023 else "HOLD"
res={}
for mk,path,cost,stress,variants in (("XAUUSD","data/XAUUSD_M15.csv",0.40,1.0,(("G_cont",1),("G_fade_control",-1))),("US30","data/USA30IDXUSD15.csv",3.0,6.0,(("U_fade",-1),("U_cont_control",1)))):
    rows=load(path)
    for nm,side in variants:
        for N in (24,48):
            for cn,c in (("gross",0),("base",cost),("stress",stress)):
                g={}
                for ts,p,b in trades(rows,N,24,side,c): g.setdefault(sp(ts),[]).append(p)
                d={s:stats(v) for s,v in g.items()}; d["DEV+VAL"]=stats(g.get("DEV",[])+g.get("VAL",[]))
                res[f"{mk}_{nm}_N{N}_H24_{cn}"]=d
json.dump(res,open("results_horizon.json","w"),indent=1)
for k,d in res.items():
    if k.endswith(("gross","base")): print(k.ljust(34),' | '.join(f"{s}:{d.get(s,{}).get('n')},{d.get(s,{}).get('mean')},t{d.get(s,{}).get('t')}" for s in ("DEV","VAL","HOLD","DEV+VAL")))
