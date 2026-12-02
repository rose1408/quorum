"""Gold news-reaction study (pre-registered). No surprise/consensus data: reaction only.
Events: NFP (first Friday 08:30 ET; rule-based, holiday shifts not corrected) 2018-2026,
FOMC statement (14:00 ET) 2021-2026 from federalreserve.gov. CPI not included (dates not sourced).
Entry = open of bar after the release bar, direction = release bar close-open. Stop 1 ATR(14, pre-release), time exit.
Splits: DEV 2018-2021, VAL 2022-2023, HOLD 2024-2026. Cost 0.40 USD base, 1.50 stress (news spreads), 1 oz (0.01 lot)."""
import datetime as dt, json, math
from zoneinfo import ZoneInfo
from load import load
NY=ZoneInfo('America/New_York'); UTC=dt.timezone.utc
FOMC={2026:"1-28 3-18 4-29 6-17 7-29 9-16 10-28 12-9",2025:"1-29 3-19 5-7 6-18 7-30 9-17 10-29 12-10",2024:"1-31 3-20 5-1 6-12 7-31 9-18 11-7 12-18",
2023:"2-1 3-22 5-3 6-14 7-26 9-20 11-1 12-13",2022:"1-26 3-16 5-4 6-15 7-27 9-21 11-2 12-14",2021:"1-27 3-17 4-28 6-16 7-28 9-22 11-3 12-15"}
def events():
    ev=[]
    for y in range(2018,2027):
        for m in range(1,13):
            d=dt.date(y,m,1)
            while d.weekday()!=4:d+=dt.timedelta(1)
            ev.append(('NFP',dt.datetime(d.year,d.month,d.day,8,30,tzinfo=NY).astimezone(UTC)))
    for y,s in FOMC.items():
        for p in s.split():
            m,d=map(int,p.split('-')); ev.append(('FOMC',dt.datetime(y,m,d,14,0,tzinfo=NY).astimezone(UTC)))
    return ev
def split(y): return 'DEV' if y<=2021 else 'VAL' if y<=2023 else 'HOLD'
def stats(x):
    n=len(x)
    if n<2:return dict(n=n)
    mu=sum(x)/n; sd=math.sqrt(sum((a-mu)**2 for a in x)/(n-1))
    return dict(n=n,mean=round(mu,2),t=round(mu/(sd/math.sqrt(n)),2) if sd else 0,total=round(sum(x),1))
def main():
    rows=load('data/XAUUSD_M15.csv'); idx={t:i for i,(t,*_) in enumerate(rows)}
    res={}
    for kind,t in events():
        ts=int(t.timestamp()); i=idx.get(ts)
        if i is None or i<20 or i+10>=len(rows):continue
        atr=sum(rows[j][2]-rows[j][3] for j in range(i-14,i))/14
        _,o,h,l,c=rows[i]
        if c==o:continue
        d=1 if c>o else -1
        for mode,sg in (('cont',1),('fade',-1)):
            for hold in (4,8):
                side=d*sg; e=rows[i+1][1]; stop=e-side*atr; ex=None
                for j in range(i+1,i+1+hold):
                    _,_,hh,ll,cc=rows[j]
                    if side==1 and ll<=stop: ex=stop;break
                    if side==-1 and hh>=stop: ex=stop;break
                if ex is None: ex=rows[i+hold][4]
                g=(ex-e)*side
                for cn,cost in (('base',0.40),('stress',1.50)):
                    for k in (kind,'ALL'):
                        res.setdefault(f'{k}_{mode}_{hold}_{cn}',{}).setdefault(split(t.year),[]).append(g-cost)
    out={k:{s:stats(v) for s,v in d.items()} for k,d in res.items()}
    json.dump(out,open('results_news.json','w'),indent=1)
    for k,d in out.items():
        if k.endswith('base') and k.startswith(('ALL','NFP','FOMC')): print(k,{s:(v.get('n'),v.get('mean'),v.get('t')) for s,v in sorted(d.items())})
main()
