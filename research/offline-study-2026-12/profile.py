"""Market profiles from long MT5 history: how each market actually behaves (statistics, not trading rules).
Per market: hourly volatility and drift (UTC), day-of-week, variance ratios (trend vs mean reversion), volatility clustering,
yearly drift and range, and a cost-to-range check. Derived numbers only, so they can be shared without the raw exports.
Returns are close-to-close inside one session (a gap longer than 3 bars breaks the chain)."""
import csv, calendar, json, math, datetime as dt
from load import load
import study_step

def returns(rows, tf):
    out=[]
    for a,b in zip(rows,rows[1:]):
        if b[0]-a[0]<=3*tf and a[4]>0: out.append((b[0], math.log(b[4]/a[4])*1e4, (b[2]-b[3])/a[4]*1e4))  # ts, ret bps, range bps
    return out
def mean(x): return sum(x)/len(x) if x else 0.0
def sd(x):
    m=mean(x); return math.sqrt(sum((v-m)**2 for v in x)/(len(x)-1)) if len(x)>1 else 0.0
def tstat(x): s=sd(x); return round(mean(x)/(s/math.sqrt(len(x))),2) if len(x)>2 and s else 0.0
def ac1(x):
    if len(x)<10: return 0.0
    m=mean(x); d=sum((v-m)**2 for v in x)
    return round(sum((a-m)*(b-m) for a,b in zip(x,x[1:]))/d,4) if d else 0.0
def vr(closes_ts, rows, q, tf, year=None):
    """Overlapping variance ratio inside contiguous session chains: Var(q-bar return)/(q*Var(1-bar return)). 1 = random walk."""
    r1=[];rq=[];run=[rows[0]];chains=[]
    for a,b in zip(rows,rows[1:]):
        if b[0]-a[0]<=3*tf: run.append(b)
        else: chains.append(run);run=[b]
    chains.append(run)
    for ch in chains:
        if len(ch)<=q+2: continue
        if year and dt.datetime.fromtimestamp(ch[0][0],dt.timezone.utc).year!=year: continue
        lc=[math.log(x[4]) for x in ch]
        r1+=[lc[i+1]-lc[i] for i in range(len(lc)-1)]; rq+=[lc[i+q]-lc[i] for i in range(len(lc)-q)]
    if len(rq)<200: return None
    m1=mean(r1);mq=mean(rq)
    v1=sum((x-m1)**2 for x in r1)/len(r1);vq=sum((x-mq)**2 for x in rq)/len(rq)
    return round(vq/(q*v1),3) if v1 else None
def profile(name, rows, tf, cost_price):
    R=returns(rows,tf); by_h={};by_d={};by_y={}
    for ts,r,g in R:
        d=dt.datetime.fromtimestamp(ts,dt.timezone.utc)
        by_h.setdefault(d.hour,[]).append((r,g)); by_d.setdefault(d.weekday(),[]).append((r,g)); by_y.setdefault(d.year,[]).append((r,g))
    allr=[r for _,r,_ in R]; allg=[g for *_,g in R]
    tot_abs=sum(abs(r) for r in allr) or 1
    P={"market":name,"timeframe_seconds":tf,"bars":len(rows),"first":dt.datetime.fromtimestamp(rows[0][0],dt.timezone.utc).strftime("%Y-%m-%d"),
       "last":dt.datetime.fromtimestamp(rows[-1][0],dt.timezone.utc).strftime("%Y-%m-%d"),
       "median_bar_range_bps":round(sorted(allg)[len(allg)//2],2),"mean_abs_return_bps":round(mean([abs(r) for r in allr]),2),
       "return_ac1":ac1(allr),"abs_return_ac1":ac1([abs(r) for r in allr]),
       "variance_ratio":{str(q):vr(None,rows,q,tf) for q in (4,12,48)},
       "variance_ratio_48_by_year":{str(y):vr(None,rows,48,tf,y) for y in range(2018,2027)},
       "cost_to_median_range":round(cost_price/(sorted(allg)[len(allg)//2]*1e-4*rows[-1][4]),3),
       "hour_utc":{h:{"share_of_abs_move":round(sum(abs(r) for r,_ in v)/tot_abs,4),"mean_range_bps":round(mean([g for _,g in v]),2),
                      "mean_ret_bps":round(mean([r for r,_ in v]),3),"t":tstat([r for r,_ in v]),"ac1":ac1([r for r,_ in v]),"n":len(v)} for h,v in sorted(by_h.items())},
       "weekday":{d:{"mean_range_bps":round(mean([g for _,g in v]),2),"mean_ret_bps":round(mean([r for r,_ in v]),3),"t":tstat([r for r,_ in v])} for d,v in sorted(by_d.items())},
       "year":{y:{"mean_range_bps":round(mean([g for _,g in v]),2),"total_ret_pct":round(sum(r for r,_ in v)/100,1),"n":len(v)} for y,v in sorted(by_y.items())}}
    return P
if __name__=="__main__":
    out=[]
    out.append(profile("XAUUSD",load("data/XAUUSD_M15.csv"),900,0.30))
    out.append(profile("US30",load("data/USA30IDXUSD15.csv"),900,3.0))
    out.append(profile("STEP_INDEX",study_step.load_mt5("data/Step_Index_M5.csv"),300,0.15))
    json.dump(out,open("market_profiles.json","w"),indent=1)
    for p in out:
        print(p["market"],p["first"],p["last"],"bars",p["bars"],"medRange_bps",p["median_bar_range_bps"],"ac1",p["return_ac1"],"|ac1|",p["abs_return_ac1"],"VR",p["variance_ratio"],"cost/range",p["cost_to_median_range"])
        top=sorted(p["hour_utc"].items(),key=lambda kv:-kv[1]["share_of_abs_move"])[:4]
        print("  busiest UTC hours",[(h,v["share_of_abs_move"]) for h,v in top])
        sig=[(h,v["mean_ret_bps"],v["t"]) for h,v in p["hour_utc"].items() if abs(v["t"])>=3]
        print("  hours with |t|>=3 drift",sig)
        print("  weekday t",{d:v["t"] for d,v in p["weekday"].items()})
