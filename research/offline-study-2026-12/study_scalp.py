"""Gold scalping study, M5 and M15 (pre-registered, fixed before results).
1 oz (0.01 lot). Entry = open of the bar after the signal. One position at a time. Stop checked before target inside a bar.
Cost per round trip: base 0.30, stress 0.60, gross 0 (spread column in the export is a constant, so costs are assumptions).
M5 file 2024-02..2026-11 split DEV 2024-02..2025-02, VAL 2025-03..2025-12, HOLD 2026. M15 2018-06..2026-11 split by year 2018-21 / 2022-23 / 2024-26.
Candidate rule: net mean > 0 in all three splits AND DEV+VAL pooled t > 2.5 (9 variants x 2 timeframes, so a lone t of 2 is expected by chance)."""
import datetime as dt, json, math, sys
from zoneinfo import ZoneInfo
from load import load
LON=ZoneInfo('Europe/London'); NY=ZoneInfo('America/New_York'); UTC=dt.timezone.utc
def ema(x,n):
    a=2/(n+1); o=[x[0]]
    for v in x[1:]: o.append(o[-1]+a*(v-o[-1]))
    return o
def prep(rows):
    n=len(rows); H=[r[2] for r in rows]; L=[r[3] for r in rows]; C=[r[4] for r in rows]
    tr=[H[0]-L[0]]+[max(H[i]-L[i],abs(H[i]-C[i-1]),abs(L[i]-C[i-1])) for i in range(1,n)]
    atr=[0]*n; s=0
    for i in range(n):
        s+=tr[i]
        if i>=14:s-=tr[i-14]
        atr[i]=s/min(i+1,14)
    rsi=[50]*n
    for i in range(2,n):
        g=sum(max(C[j]-C[j-1],0) for j in (i-1,i)); l=sum(max(C[j-1]-C[j],0) for j in (i-1,i))
        rsi[i]=100 if l==0 and g>0 else 50 if l==0 else 100-100/(1+g/l)
    return dict(atr=atr,e20=ema(C,20),e100=ema(C,100),rsi=rsi)
def sess_starts(rows,tz,h,m):
    out={}
    for i,r in enumerate(rows):
        d=dt.datetime.fromtimestamp(r[0],UTC).astimezone(tz)
        if d.hour==h and d.minute==m and d.weekday()<5: out[d.date()]=i
    return out
def variants(rows,tf):
    P=prep(rows); n=len(rows); H=[r[2] for r in rows]; L=[r[3] for r in rows]; C=[r[4] for r in rows]; O=[r[1] for r in rows]
    atr,e20,e100,rsi=P['atr'],P['e20'],P['e100'],P['rsi']; v={}
    def mk(name,sig,stop,tp,mx): v[name]=(sig,stop,tp,mx)
    def brk(i):
        if i<100:return 0
        hi=max(H[i-12:i]); lo=min(L[i-12:i]); return 1 if C[i]>hi else -1 if C[i]<lo else 0
    mk('B1_break12',brk,1.0,1.5,12)
    mk('B2_break12_trend',lambda i:(lambda s:s if s==(1 if e20[i]>e100[i] else -1) else 0)(brk(i)),1.0,1.5,12)
    def pb(i):
        if i<100:return 0
        if e20[i]>e100[i] and L[i]<=e20[i]<C[i]:return 1
        if e20[i]<e100[i] and H[i]>=e20[i]>C[i]:return -1
        return 0
    mk('P1_pullback_ema20',pb,1.0,1.0,12)
    mk('R1_rsi2_revert',lambda i:1 if i>100 and rsi[i]<5 else -1 if i>100 and rsi[i]>95 else 0,1.5,0.8,6)
    mk('R2_rsi2_with_trend',lambda i:1 if i>100 and rsi[i]<5 and C[i]>e100[i] else -1 if i>100 and rsi[i]>95 and C[i]<e100[i] else 0,1.5,0.8,6)
    def imp(i):
        if i<100 or atr[i-1]<=0:return 0
        rg=H[i]-L[i]
        if rg<2*atr[i-1] or rg==0:return 0
        pos=(C[i]-L[i])/rg
        return 1 if pos>=0.75 else -1 if pos<=0.25 else 0
    mk('M1_impulse_continue',imp,1.0,1.0,6)
    mk('M2_impulse_fade',lambda i:-imp(i),1.0,1.0,6)
    # opening range breakouts: range = first 15 minutes; signal first close beyond within 90 minutes
    k=3 if tf==300 else 1; win=18 if tf==300 else 6
    for nm,tz,h,m in (('S1_orb_london',LON,8,0),('S2_orb_ny',NY,9,30)):
        st=sess_starts(rows,tz,h,m); sg={}
        for d,i0 in st.items():
            if i0+k+win>=n:continue
            hi=max(H[i0:i0+k]); lo=min(L[i0:i0+k])
            for j in range(i0+k,i0+k+win):
                if rows[j][0]-rows[i0][0]>(k+win)*tf:break
                if C[j]>hi: sg[j]=1;break
                if C[j]<lo: sg[j]=-1;break
        mk(nm,lambda i,sg=sg:sg.get(i,0),1.0,1.5,12)
    return v,atr
def run(rows,var,atr,cost):
    sig,stp,tp,mx=var; n=len(rows); out=[]; i=0
    while i<n-mx-2:
        s=sig(i)
        if s==0 or atr[i]<=0: i+=1; continue
        e=rows[i+1][1]; a=atr[i]; stop=e-s*stp*a; tgt=e+s*tp*a; ex=None; j=i+1
        for j in range(i+1,i+1+mx):
            _,_,h,l,c=rows[j]
            if s==1:
                if l<=stop: ex=stop;break
                if h>=tgt: ex=tgt;break
            else:
                if h>=stop: ex=stop;break
                if l<=tgt: ex=tgt;break
        if ex is None: ex=rows[j][4]
        out.append((rows[i][0],(ex-e)*s-cost)); i=j+1
    return out
def stats(x):
    n=len(x)
    if n<3:return dict(n=n)
    mu=sum(x)/n; sd=math.sqrt(sum((a-mu)**2 for a in x)/(n-1))
    return dict(n=n,mean=round(mu,3),t=round(mu/(sd/math.sqrt(n)),2) if sd else 0,total=round(sum(x),1),win=round(sum(1 for a in x if a>0)/n,3))
def splitter(tfname):
    def f(ts):
        d=dt.datetime.fromtimestamp(ts,UTC); k=d.year*100+d.month
        if tfname=='M5': return 'DEV' if k<=202502 else 'VAL' if k<=202512 else 'HOLD'
        return 'DEV' if d.year<=2021 else 'VAL' if d.year<=2023 else 'HOLD'
    return f
res={}
for tfname,tf,path in (('M5',300,'data/XAUUSD_M5.csv'),('M15',900,'data/XAUUSD_M15.csv')):
    rows=load(path); V,atr=variants(rows,tf); sp=splitter(tfname)
    for name,var in V.items():
        for cn,cost in (('gross',0),('base',0.30),('stress',0.60)):
            tr=run(rows,var,atr,cost); g={}
            for ts,p in tr: g.setdefault(sp(ts),[]).append(p)
            res[f'{tfname}_{name}_{cn}']={s:stats(x) for s,x in g.items()}
            res[f'{tfname}_{name}_{cn}']['DEV+VAL']=stats(g.get('DEV',[])+g.get('VAL',[]))
json.dump(res,open('results_scalp.json','w'),indent=1)
for k,d in res.items():
    if k.endswith('_base') or k.endswith('_gross'):
        print(k.ljust(34),' | '.join(f"{s}:{d.get(s,{}).get('n')},{d.get(s,{}).get('mean')},t{d.get(s,{}).get('t')}" for s in ('DEV','VAL','HOLD','DEV+VAL')))
