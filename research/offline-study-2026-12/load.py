import csv, calendar, sys
def load(path):
    rows=[]
    with open(path,newline='') as f:
        for r in csv.reader(f, delimiter='\t' if '\t' in open(path).readline() else ','):
            if not r or not r[0][:1].isdigit(): continue
            d,t=r[0].split(' ')
            y,m,dd=(int(x) for x in d.replace('.','-').split('-')); hh,mm=(int(x) for x in t.split(':')[:2])
            ts=calendar.timegm((y,m,dd,hh,mm,0))
            rows.append((ts,float(r[1]),float(r[2]),float(r[3]),float(r[4])))
    return rows
