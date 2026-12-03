"""Pre-registered test of the owner's three EA rule sets on the candidate Step Index replacements (rules and costs fixed BEFORE results).
Times are UTC (Exness server time = UTC+0 per the owner's rules page). Philippine time = UTC+8. Fixed UTC clock all year (no DST shift) - a stated limitation.
Data: MT5 M15 exports (200,000-bar cap each). Splits by year: DEV <=2021, VAL 2022-23, HOLD 2024-26. Entry at the next bar open; stops filled at level (or open if gapped).
AllLong:  DE30 buy 07:05 UTC -> close 20:55 UTC next day's... (DE30 3:05 PM PH -> 4:55 AM PH next morning); USTEC buy 23:05 UTC -> close 21:50 UTC next day (7:05 AM PH -> 5:50 AM PH). 5% stop.
SellOnWed: buy first M15 open at/after Mon-open 23:04 UTC Sunday (DE30: Mon 07:04 UTC) if open < N-day MA of daily closes (DE30 40, USTEC 9); close Wed 20:55 UTC. 5% stop. Control: no MA filter.
ZoneBreak: zone = high/low of bars opening in [start, orders); buy stop at top, sell stop at bottom, placed at 'orders'; cancel+close at 'close'.
   XAUUSD zone 01:05-04:05 UTC, close 16:55 UTC (gold hours from the owner's page; stop 1% of price). XAGUSD: same hours/stop as gold (assumption: the owner gave no silver rule).
   BTCUSD zone 03:00-07:00 UTC, orders 07:00, close 18:00 UTC; stop = other side of zone; first fill cancels the other (one trade a day).
Costs (assumed, round trip, price units): USTEC 2.0 (stress 4), DE30 1.5 (3), XAUUSD 0.40 (1.0), XAGUSD 0.04 (0.10), BTCUSD 25 (60). Stats are on % return per trade (pnl/entry)."""
import json, math, datetime as dt, bisect
from load import load
UTC=dt.timezone.utc
def D(ts): return dt.datetime.fromtimestamp(ts,UTC)
def split(ts):
    y=D(ts).year; return "DEV" if y<=2021 else "VAL" if y<=2023 else "HOLD"
def stats(v):
    n=len(v)
    if n<3: return {"n":n}
    m=sum(v)/n; sd=math.sqrt(sum((a-m)**2 for a in v)/(n-1))
    return {"n":n,"mean_bp":round(m*1e4,2),"t":round(m/(sd/math.sqrt(n)),2) if sd else 0,"win":round(sum(1 for a in v if a>0)/n,3),"worst_bp":round(min(v)*1e4,1)}
class Mkt:
    def __init__(s,name,path):
        s.name=name; s.rows=load(path); s.T=[r[0] for r in s.rows]
        s.dc={}
        for r in s.rows:
            d=D(r[0])
            if (d.hour,d.minute)<=(20,45): s.dc[d.date()]=r[4]
        s.days=sorted(s.dc)
    def first_at_or_after(s,ts,tol=3600):
        i=bisect.bisect_left(s.T,ts)
        return i if i<len(s.T) and s.T[i]-ts<=tol else None
    def ma(s,date,n):
        prev=[s.dc[d] for d in s.days if d<date][-n:]
        return sum(prev)/n if len(prev)==n else None
    def long_trade(s,i0,exit_ts,cost,stop=0.05):
        if i0 is None: return None
        R=s.rows; e=R[i0][1]; stp=e*(1-stop); j=i0
        while j<len(R) and R[j][0]<=exit_ts:
            if R[j][3]<=stp: return ((stp-e)-cost)/e, R[i0][0]
            j+=1
        j-=1
        if j<=i0 or R[j][0]<exit_ts-3600: return None
        return ((R[j][4]-e)-cost)/e, R[i0][0]
def ts(date,h,m=0): return dt.datetime(date.year,date.month,date.day,h,m,tzinfo=UTC).timestamp()
def all_long(M,buy_h,buy_m,close_h,close_m,cost,overnight=True):
    out={}
    for d in M.days:
        if d.weekday()>4: continue
        i0=M.first_at_or_after(ts(d,buy_h,buy_m))
        if i0 is None: continue
        cd=d+dt.timedelta(days=1 if overnight else 0)
        t=M.long_trade(i0,ts(cd,close_h,close_m),cost)
        if t: out.setdefault(split(t[1]),[]).append(t[0])
    return out
def sell_on_wed(M,n,start_h,start_m,cost,filt=True,monday_utc=False):
    out={}
    for d in M.days:
        if d.weekday()!=0: continue
        day0=d if monday_utc else d-dt.timedelta(days=1)
        i0=M.first_at_or_after(ts(day0,start_h,start_m))
        if i0 is None: continue
        ma=M.ma(d,n)
        if ma is None: continue
        if filt and not M.rows[i0][1]<ma: continue
        t=M.long_trade(i0,ts(d+dt.timedelta(days=2),20,55),cost)
        if t: out.setdefault(split(t[1]),[]).append(t[0])
    return out
def zone_break(M,zs,zm,oh,om,ch,cm,cost,stop_mode,one_trade):
    out={}
    R=M.rows
    for d in M.days:
        if d.weekday()>4: continue
        z0=ts(d,zs,zm); z1=ts(d,oh,om); cl=ts(d,ch,cm)
        zb=[r for r in R[bisect.bisect_left(M.T,z0):bisect.bisect_left(M.T,z1)]]
        if len(zb)<8: continue
        hi=max(r[2] for r in zb); lo=min(r[3] for r in zb)
        if hi<=lo: continue
        j=bisect.bisect_left(M.T,z1)
        pos=[]  # (side,entry,stop,entry_ts)
        done=False
        while j<len(R) and R[j][0]<cl and not done:
            r=R[j]
            if not pos or not one_trade:
                for side in ("B","S"):
                    if any(p[0]==side for p in pos): continue
                    if side=="B" and r[2]>=hi: e=max(r[1],hi); st=(lo if stop_mode=="zone" else e*0.99)
                    elif side=="S" and r[3]<=lo: e=min(r[1],lo); st=(hi if stop_mode=="zone" else e*1.01)
                    else: continue
                    pos.append([side,e,st,r[0],None])
                    if one_trade: break
            # stops, checked on this and later bars (entry bar included, conservative)
            for p in pos:
                if p[4] is not None: continue
                if p[0]=="B" and r[3]<=p[2]: p[4]=p[2]
                if p[0]=="S" and r[2]>=p[2]: p[4]=p[2]
            j+=1
        last=None
        k=bisect.bisect_left(M.T,cl)-1
        if k>=0 and R[k][0]>=cl-3600: last=R[k][4]
        for p in pos:
            ex=p[4] if p[4] is not None else last
            if ex is None: continue
            pnl=(ex-p[1]) if p[0]=="B" else (p[1]-ex)
            out.setdefault(split(p[3]),[]).append((pnl-cost)/p[1])
    return out
def run(cost_sets,fn):
    res={}
    for cn,c in cost_sets.items():
        g=fn(c); res[cn]={k:stats(v) for k,v in sorted(g.items())}
        allv=[x for v in g.values() for x in v]; res[cn]["ALL"]=stats(allv)
    return res
RES={}
mk={n:Mkt(n,f"data/{n}_M15.csv") for n in ("USTEC","DE30","XAUUSD","XAGUSD","BTCUSD")} if False else None
def load_m(n,p): return Mkt(n,p)
US=load_m("USTEC","data/USTEC_M15.csv"); DE=load_m("DE30","data/DE30_M15.csv")
XAU=load_m("XAUUSD","data/XAUUSD_M15.csv"); XAG=load_m("XAGUSD","data/XAGUSD_M15.csv"); BTC=load_m("BTCUSD","data/BTCUSD_M15.csv")
C=lambda b,s:{"base":b,"stress":s}
RES["USTEC all_long"]=run(C(2.0,4.0),lambda c:all_long(US,23,5,21,50,c))
RES["DE30 all_long"]=run(C(1.5,3.0),lambda c:all_long(DE,7,5,20,55,c))
RES["USTEC sell_on_wed (MA9)"]=run(C(2.0,4.0),lambda c:sell_on_wed(US,9,23,4,c))
RES["USTEC sell_on_wed no filter"]=run(C(2.0,4.0),lambda c:sell_on_wed(US,9,23,4,c,filt=False))
RES["DE30 sell_on_wed (MA40)"]=run(C(1.5,3.0),lambda c:sell_on_wed(DE,40,7,4,c,monday_utc=True))
RES["DE30 sell_on_wed no filter"]=run(C(1.5,3.0),lambda c:sell_on_wed(DE,40,7,4,c,filt=False,monday_utc=True))
RES["XAUUSD zone_break"]=run(C(0.40,1.0),lambda c:zone_break(XAU,1,5,4,5,16,55,c,"pct",False))
RES["XAGUSD zone_break"]=run(C(0.04,0.10),lambda c:zone_break(XAG,1,5,4,5,16,55,c,"pct",False))
RES["BTCUSD zone_break"]=run(C(25,60),lambda c:zone_break(BTC,3,0,7,0,18,0,c,"zone",True))
RES["_meta"]={"bars":{n:(len(m.rows),D(m.rows[0][0]).date().isoformat(),D(m.rows[-1][0]).date().isoformat()) for n,m in (("USTEC",US),("DE30",DE),("XAUUSD",XAU),("XAGUSD",XAG),("BTCUSD",BTC))},"tests":9}
json.dump(RES,open("results_newmarkets.json","w"),indent=1,default=str)
for k,v in RES.items():
    if k=="_meta": print(v); continue
    print("##",k)
    for cn in ("base","stress"):
        print(" ",cn,{s:(x.get("n"),x.get("mean_bp"),x.get("t"),x.get("win")) for s,x in v[cn].items()})
