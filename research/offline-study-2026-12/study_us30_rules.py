"""Backtest of the owner's two US30 rule sets on 8 years of MT5 M15 history (fixed before results; Philippine time = UTC+8).
Monday dip: enter Mon 07:04 PH (Sun 23:04 UTC; first M15 bar open at or after it), buy only when price is below the 25-day MA of daily closes
(daily close = last bar at or before 20:45 UTC each trading day), 5% stop, close Wed 04:55 PH (Tue 20:55 UTC; bar close of 20:45).
Controls: same entry without the MA filter, and above-MA only.
All day long: enter daily 07:05 to 07:10 PH (23:05 UTC; first bar open at or after 23:00 as the M15 proxy), 5% stop, close next day 05:50 PH (21:50 UTC prev -> use the 21:45 bar close, i.e. the last bar before 21:50 UTC).
Cost 3.0 points per round trip (stress 6). Index points; 5% stop is rarely hit. Splits by year DEV 2018-21 VAL 2022-23 HOLD 2024-26."""
import json, math, datetime as dt
from load import load
UTC=dt.timezone.utc
rows=load("data/USA30IDXUSD15.csv"); T=[r[0] for r in rows]
idx={t:i for i,t in enumerate(T)}
def D(ts): return dt.datetime.fromtimestamp(ts,UTC)
# daily closes: last bar with time <= 20:45 UTC on each date
dc={}
for r in rows:
    d=D(r[0])
    if (d.hour,d.minute)<=(20,45): dc[d.date()]=(r[0],r[4])
days=sorted(dc)
def ma25(date):
    prev=[dc[d][1] for d in days if d<date][-25:]
    return sum(prev)/25 if len(prev)==25 else None
def sp(ts):
    y=D(ts).year; return "DEV" if y<=2021 else "VAL" if y<=2023 else "HOLD"
import bisect
def first_bar_at_or_after(ts):
    i=bisect.bisect_left(T,ts)
    return i if i<len(T) and T[i]-ts<=3600 else None
def trade(i0,exit_ts,cost,stop=0.05):
    if i0 is None: return None
    e=rows[i0][1]; stp=e*(1-stop)
    j=i0
    while j<len(rows) and rows[j][0]<=exit_ts:
        if rows[j][3]<=stp: return (stp-e)-cost, rows[i0][0]
        j+=1
    j-=1
    if j<=i0 or rows[j][0]<exit_ts-3600: return None
    return (rows[j][4]-e)-cost, rows[i0][0]
def stats(v):
    n=len(v)
    if n<3:return {"n":n}
    m=sum(v)/n;sd=math.sqrt(sum((a-m)**2 for a in v)/(n-1))
    return {"n":n,"mean":round(m,2),"t":round(m/(sd/math.sqrt(n)),2) if sd else 0,"total":round(sum(v),0),"win":round(sum(1 for a in v if a>0)/n,3),"worst":round(min(v),0)}
res={}
for cn,cost in (("gross",0),("base",3.0),("stress",6.0)):
    g={"monday_dip_below_ma":{},"monday_no_filter":{},"monday_above_ma":{},"all_day_long":{}}
    for r in rows:
        d=D(r[0])
        # Monday session start: Sunday 23:00 UTC bar
        if d.weekday()==6 and (d.hour,d.minute)==(23,0):
            i0=first_bar_at_or_after(r[0]+4*60)  # first M15 open at or after 23:04 UTC (the 23:15 bar)
            mon=(d+dt.timedelta(days=2)).date()
            ma=ma25(d.date()+dt.timedelta(days=1)); ex=dt.datetime(mon.year,mon.month,mon.day,20,55,tzinfo=UTC).timestamp()
            if ma is None or i0 is None: continue
            t=trade(i0,ex,cost)
            if not t: continue
            below=rows[i0][1]<ma
            g["monday_no_filter"].setdefault(sp(t[1]),[]).append(t[0])
            (g["monday_dip_below_ma"] if below else g["monday_above_ma"]).setdefault(sp(t[1]),[]).append(t[0])
        if d.weekday()<=3 or d.weekday()==6:   # Sun..Thu 23:00 start -> next day exit
            if (d.hour,d.minute)==(23,0):
                nxt=(d+dt.timedelta(days=1)); ex=dt.datetime(nxt.year,nxt.month,nxt.day,21,50,tzinfo=UTC).timestamp()
                i0=first_bar_at_or_after(r[0]+5*60)
                t=trade(i0,ex,cost)
                if t: g["all_day_long"].setdefault(sp(t[1]),[]).append(t[0])
    for k,v in g.items():
        allv=sum(v.values(),[])
        res[f"{k}_{cn}"]={s:stats(x) for s,x in v.items()}|{"ALL":stats(allv)}
json.dump(res,open("results_us30_rules.json","w"),indent=1)
for k,d in res.items():
    if not k.endswith("stress"): print(k.ljust(34),' | '.join(f"{s}:{d.get(s,{}).get('n')},{d.get(s,{}).get('mean')},t{d.get(s,{}).get('t')}" for s in ("DEV","VAL","HOLD","ALL")))
