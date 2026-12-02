"""Step Index (Deriv synthetic, M5, 24/7) with the same pre-registered process. Research only.
Splits: DEV 2022-12..2024-06, VAL 2024-07..2025-06, HOLD 2025-07..2026-12. Cost per round trip: 0.15 points (average MT5 spread
in the export is 1 to 2 points of 0.1); stress 0.30. Session ideas (NY open) do not apply to a 24/7 synthetic, so they are replaced
by a one-hour momentum continue/fade."""
import csv, calendar, json, sys, statistics, math, collections
import study

def load_mt5(path):
    rows=[]
    with open(path,newline='') as f:
        r=csv.reader(f,delimiter='\t'); next(r)
        for x in r:
            y,m,d=(int(v) for v in x[0].split('.')); hh,mm=(int(v) for v in x[1].split(':')[:2])
            rows.append((calendar.timegm((y,m,d,hh,mm,0)),float(x[2]),float(x[3]),float(x[4]),float(x[5])))
    return rows
def split(ts):
    y,m=study.ymd(ts)[:2]; k=y*12+m
    return "DEV" if k<=2024*12+6 else "VAL" if k<=2025*12+6 else "HOLD"
study.split=split

def variants(c):
    atr,sma,rsi=study.indicators(c); n=len(c)
    V={k:v for k,v in study.build("STEP",c,atr,sma,rsi).items() if k.startswith(("S1","S2","S6"))}
    for name,sg in (("S3_mom12_continue",1),("S4_mom12_fade",-1)):
        def ent(i,sg=sg):
            if i<12 or atr[i] is None or c[i][0]-c[i-12][0]!=3600: return None
            d=c[i][4]-c[i-12][4]
            if abs(d)<1.5*atr[i]: return None
            return (sg*(1 if d>0 else -1),2*atr[i],None)
        def ex(i0,j,side,entry,stop):
            if j-i0>=12: return c[j][4]
        V[name]=(ent,ex)
    h=collections.defaultdict(list)
    for k,x in enumerate(c):
        if split(x[0])!="DEV": continue
        if study.ymd(x[0])[4]==0 and k+12<n and c[k+12][0]==x[0]+3600: h[study.ymd(x[0])[3]].append((c[k+11][4]-x[1])/x[1]*1e4)
    mean={k:statistics.fmean(v) for k,v in h.items() if len(v)>300}
    best=max(mean,key=mean.get); worst=min(mean,key=mean.get)
    for name,hr,sg in (("S5_hour%02d_long"%best,best,1),("S5_hour%02d_short"%worst,worst,-1)):
        starts={k for k,x in enumerate(c) if study.ymd(x[0])[3]==hr and study.ymd(x[0])[4]==0 and k+12<n and c[k+12][0]==x[0]+3600}
        def ent(i,starts=starts,sg=sg): return (sg,None,None) if (i+1) in starts else None
        def ex(i0,j,side,entry,stop):
            if j==i0+12: return c[j][4]
        V[name]=(ent,ex)
    return V,{"best_hour":(best,round(mean[best],2)),"worst_hour":(worst,round(mean[worst],2))}

if __name__=="__main__":
    c=load_mt5("data/Step_Index_M5.csv")
    V,info=variants(c); out={"tod":info,"rows":len(c),"variants":{}}
    ref={per:None for per in ("DEV","VAL","HOLD")}
    for per in ref:
        xs=[x for x in c if split(x[0])==per]; ref[per]=round((xs[-1][4]/xs[0][1]-1)*100,2)
    out["buy_and_hold_pct"]=ref
    for name,(ent,ex) in V.items():
        for label,cost in (("base",0.15),("stress",0.30),("gross",0.0)):
            tr=study.run(c,ent,ex,cost); out["variants"][name+"|"+label]=study.by_period(tr)
    json.dump(out,open("results_step.json","w"),indent=1)
    print(json.dumps({"tod":info,"bh":ref}))
