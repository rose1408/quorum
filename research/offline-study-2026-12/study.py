"""Offline, pre-registered strategy study on the owner's MT5 M15 history. Research only.
Entry is always at the OPEN of the bar after the signal bar (no lookahead). Stops are checked on bar high/low, stop first.
Splits by time: DEV 2018-2021, VAL 2022-2023, HOLD 2024-2026 (looked at once, after variants were fixed)."""
import math, calendar, statistics, collections, json, sys
from load import load

DATA={"XAUUSD":"data/XAUUSD_M15.csv","US30":"data/USA30IDXUSD15.csv"}
COST={"XAUUSD":0.40,"US30":3.0}            # round-trip price units: spread + slippage assumptions (stress = x2)
def ymd(ts): t=calendar.timegm; import time; g=time.gmtime(ts); return g.tm_year,g.tm_mon,g.tm_mday,g.tm_hour,g.tm_min,g.tm_wday
def split(ts):
    y=ymd(ts)[0]; return "DEV" if y<=2021 else "VAL" if y<=2023 else "HOLD"
def us_dst(ts):
    y,m,d,_,_,_=ymd(ts)
    if m<3 or m>11: return False
    if 3<m<11: return True
    def nth_sunday(year,month,n):
        first=calendar.weekday(year,month,1); return 1+((6-first)%7)+7*(n-1)
    if m==3: return d>=nth_sunday(y,3,2)
    return d<nth_sunday(y,11,1)

def indicators(c):
    n=len(c); atr=[None]*n; sma=[None]*n; rsi2=[None]*n
    tr=[0]*n; a=None
    for i in range(1,n):
        h,l,pc=c[i][2],c[i][3],c[i-1][4]; tr[i]=max(h-l,abs(h-pc),abs(l-pc))
    s=sum(tr[1:15]); a=s/14
    for i in range(15,n):
        a=(a*13+tr[i])/14; atr[i]=a
    run=0.0
    for i in range(n):
        run+=c[i][4]
        if i>=200: run-=c[i-200][4]
        if i>=199: sma[i]=run/200
    ag=al=None
    for i in range(1,n):
        d=c[i][4]-c[i-1][4]; g=max(d,0);ls=max(-d,0)
        if ag is None: ag,al=g,ls
        else: ag=(ag+g)/2; al=(al+ls)/2     # Wilder smoothing, period 2
        rsi2[i]=100.0 if al==0 else 100-100/(1+ag/al)
    return atr,sma,rsi2

def run(c, entries, exit_fn, cost):
    """entries(i)->(side, stop_dist or None, meta) evaluated on closed bar i; position opens at c[i+1].open.
    exit_fn(i0, j, side, entry, stop)->exit price or None, evaluated on bar j (after entry, j>=i0+1)."""
    trades=[]; i=0; n=len(c)
    while i<n-2:
        e=entries(i)
        if not e: i+=1; continue
        side,stopd,meta=e; entry=c[i+1][1]; stop=None if stopd is None else entry-side*stopd; j=i+1; out=None
        while j<n:
            o,h,l,cl=c[j][1:5]
            if stop is not None and j>i+1 or (stop is not None and j==i+1):
                if side>0 and l<=stop: out=min(stop,o); break
                if side<0 and h>=stop: out=max(stop,o); break
            x=exit_fn(i,j,side,entry,stop)
            if x is not None: out=x; break
            j+=1
        if out is None: break
        ret=(side*(out-entry)-cost)/entry*1e4
        trades.append((c[i+1][0],ret,j-i,side*(out-entry)-cost)); i=j
    return trades

def summarize(tr):
    if not tr: return dict(n=0)
    r=[x[1] for x in tr]; m=statistics.fmean(r); sd=statistics.pstdev(r) or 1e-9
    eq=0;peak=0;dd=0
    for x in r: eq+=x; peak=max(peak,eq); dd=min(dd,eq-peak)
    return dict(n=len(r),mean=round(m,2),t=round(m/(sd/math.sqrt(len(r))),2),win=round(sum(1 for x in r if x>0)/len(r)*100,1),total=round(sum(r)),dd=round(dd))

def by_period(tr):
    g=collections.defaultdict(list)
    for t in tr: g[split(t[0])].append(t)
    return {k:summarize(g[k]) for k in ("DEV","VAL","HOLD")}

def build(sym,c,atr,sma,rsi):
    V={}
    n=len(c)
    # S1 Donchian breakout trend
    for N in (48,96):
        hi=[None]*n; lo=[None]*n
        for i in range(N,n): hi[i]=max(x[2] for x in c[i-N:i]); lo[i]=min(x[3] for x in c[i-N:i])
        def ent(i,N=N,hi=hi,lo=lo):
            if atr[i] is None or hi[i] is None: return None
            if c[i][4]>hi[i]: return (1,2*atr[i],None)
            if c[i][4]<lo[i]: return (-1,2*atr[i],None)
        def ex(i0,j,side,entry,stop,N=N):
            if j-i0<N//2: return None
            seg=c[j-N//2:j]
            if side>0 and c[j][4]<min(x[3] for x in seg): return c[j][4]
            if side<0 and c[j][4]>max(x[2] for x in seg): return c[j][4]
        V["S1_donchian_%d"%N]=(ent,ex)
    # S2 pullback mean reversion in trend
    for th in (5,10):
        def ent(i,th=th):
            if sma[i] is None or atr[i] is None or rsi[i] is None: return None
            if c[i][4]>sma[i] and rsi[i]<th: return (1,2*atr[i],None)
            if c[i][4]<sma[i] and rsi[i]>100-th: return (-1,2*atr[i],None)
        def ex(i0,j,side,entry,stop):
            if j-i0>=16: return c[j][4]
            if side>0 and rsi[j] is not None and rsi[j]>50: return c[j][4]
            if side<0 and rsi[j] is not None and rsi[j]<50: return c[j][4]
        V["S2_pullback_rsi%d"%th]=(ent,ex)
    # S3/S4 NY-session continuation / fade after first 30 minutes
    idx={x[0]:k for k,x in enumerate(c)}
    sess={}
    for k,x in enumerate(c):
        ts=x[0]; h,m=ymd(ts)[3:5]
        if (h,m)==((13,30) if us_dst(ts) else (14,30)) and ymd(ts)[5]<5:
            if k+2<n and c[k+1][0]==ts+900 and c[k+2][0]==ts+1800: sess[k+1]=(1 if c[k+1][4]>c[k][1] else -1)
    for name,sg in (("S3_ny_continue",1),("S4_ny_fade",-1)):
        def ent(i,sg=sg):
            if i in sess and atr[i] is not None: return (sg*sess[i],1.5*atr[i],None)
        def ex(i0,j,side,entry,stop):
            if c[j][0]-c[i0+1][0]>=6*3600-900: return c[j][4]
        V[name]=(ent,ex)
    # S6 previous-day continuation / reversal, one trade per day
    days=collections.OrderedDict()
    for k,x in enumerate(c): days.setdefault(x[0]//86400,[]).append(k)
    dk=list(days.items()); first={}; 
    for q in range(1,len(dk)):
        pk=days[dk[q-1][0]]; cur=days[dk[q][0]]
        if len(pk)<40 or len(cur)<40 or dk[q][0]-dk[q-1][0]>3: continue
        pr=c[pk[-1]][4]-c[pk[0]][1]
        first[cur[0]-1]=(1 if pr>0 else -1, cur[-1])    # signal on the bar before the day's first bar
    for name,sg in (("S6_prevday_continue",1),("S6_prevday_reverse",-1)):
        def ent(i,sg=sg):
            if i in first: return (sg*first[i][0],None,None)
        def ex(i0,j,side,entry,stop):
            if j==first[i0][1]: return c[j][4]
        V[name]=(ent,ex)
    return V

def tod_variants(c,atr):
    """S5: best/worst UTC hour chosen on DEV only."""
    h=collections.defaultdict(list)
    for k,x in enumerate(c):
        if split(x[0])!="DEV": continue
        if ymd(x[0])[4]==0 and k+3<len(c) and c[k+3][0]==x[0]+2700:
            h[ymd(x[0])[3]].append((c[k+3][4]-x[1])/x[1]*1e4)
    mean={k:statistics.fmean(v) for k,v in h.items() if len(v)>300}
    best=max(mean,key=mean.get); worst=min(mean,key=mean.get)
    V={}
    for name,hr,sg in (("S5_hour%02d_long"%best,best,1),("S5_hour%02d_short"%worst,worst,-1)):
        starts={k for k,x in enumerate(c) if ymd(x[0])[3]==hr and ymd(x[0])[4]==0 and k+3<len(c) and c[k+3][0]==x[0]+2700 and ymd(x[0])[5]<5}
        def ent(i,starts=starts,sg=sg):
            return (sg,None,None) if (i+1) in starts else None
        def ex(i0,j,side,entry,stop): 
            if j==i0+4: return c[j][4]
        V[name]=(ent,ex)
    return V,{"best_hour":(best,round(mean[best],2)),"worst_hour":(worst,round(mean[worst],2))}

if __name__=="__main__":
    out={}
    for sym,path in DATA.items():
        c=load(path); atr,sma,rsi=indicators(c)
        V=build(sym,c,atr,sma,rsi); tv,info=tod_variants(c,atr); V.update(tv)
        # buy-and-hold reference per period
        ref={}
        for per in ("DEV","VAL","HOLD"):
            xs=[x for x in c if split(x[0])==per]; ref[per]=round((xs[-1][4]/xs[0][1]-1)*100,1)
        out[sym]={"buy_and_hold_pct":ref,"tod":info,"variants":{}}
        for name,(ent,ex) in V.items():
            for label,mult in (("base",1),("stress",2)):
                tr=run(c,ent,ex,COST[sym]*mult)
                out[sym]["variants"][name+"|"+label]=by_period(tr)
        print(sym,"done",file=sys.stderr)
    json.dump(out,open("results.json","w"),indent=1)
