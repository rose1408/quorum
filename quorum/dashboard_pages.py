"""Read-only views over recorded research evidence; no fake or estimated status."""
from __future__ import annotations

import html
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

PAGES={
"dashboard":"Dashboard","market":"Market Intelligence","agents":"AI Agent Center",
"lab":"Strategy Laboratory","evolution":"Strategy Evolution Lab","alerts":"Discovery Alerts","learning":"Continuous Learning","champions":"Champion–Challenger",
"knowledge":"Knowledge Database","forward":"Forward Testing","paper":"Paper Trading",
"portfolio":"Portfolio Intelligence","risk":"Risk and Validation","sources":"Data Sources",
"workers":"Research Workers","diagnostics":"System Diagnostics","settings":"Settings"}


def query(db,sql,args=()):
    cur=db.execute(sql,args)
    return {"columns":[d[0] for d in cur.description],"rows":[list(r) for r in cur.fetchall()]}


def page_data(path,page):
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True)) as db:
        statements={
        "market":"SELECT symbol,observed,json_extract(evidence,'$.source') AS source,json_extract(evidence,'$.timeframe_s') AS timeframe,json_extract(evidence,'$.flow') AS flow FROM market_observations ORDER BY observed DESC LIMIT 50",
        "agents":"SELECT id,symbol,json_extract(evidence,'$.exam') AS votes FROM research ORDER BY id DESC LIMIT 30",
        "lab":"SELECT id,symbol,json_extract(evidence,'$.candidates') AS experiments FROM research ORDER BY id DESC LIMIT 20",
        "learning":"SELECT id,symbol,json_extract(evidence,'$.adaptation.mode') AS search_mode,json_extract(evidence,'$.adaptation.selected') AS families,cutoff FROM research ORDER BY id DESC LIMIT 50",
        "champions":"SELECT champion,challenger,evidence FROM comparisons ORDER BY rowid DESC LIMIT 50",
        "knowledge":"SELECT id,symbol,policy,digest,cutoff,created FROM research ORDER BY id DESC LIMIT 100",
        "forward":"SELECT candidate_id,digest,evidence FROM forward_evidence ORDER BY rowid DESC LIMIT 50",
        "paper":"SELECT candidate_id,opened,closed,json_extract(evidence,'$.net_r') AS net_R,json_extract(evidence,'$.pnl') AS simulated_PnL,json_extract(evidence,'$.equity') AS virtual_equity FROM virtual_trades ORDER BY closed DESC LIMIT 100",
        "portfolio":"SELECT candidate_id,json_extract(state,'$.equity') AS virtual_equity,json_extract(state,'$.drawdown') AS drawdown,json_extract(state,'$.closed') AS completed_trades,json_extract(state,'$.halt') AS suspended FROM virtual_accounts ORDER BY candidate_id DESC LIMIT 50",
        "risk":"SELECT candidate_id,created,reason FROM suspended_candidates ORDER BY created DESC LIMIT 50",
        "sources":"SELECT symbol,bars,cutoff,digest FROM dataset_checkpoint ORDER BY cutoff DESC LIMIT 50",
        "workers":"SELECT symbol,updated,state FROM worker_status ORDER BY symbol",
        "diagnostics":"SELECT created,symbol,message FROM errors ORDER BY created DESC LIMIT 100",
        "settings":"SELECT 'disabled' AS real_orders,'read_only' AS access,'local' AS hosting"}
        if page in ("evolution","alerts"):
            return evolution_data(db,page)
        data=query(db,statements[page])
        if page=="learning":
            data["extra"]=query(db,"SELECT candidate_id,created,json_extract(result,'$.outcome') AS matched_trial_outcome,result FROM learning_trials ORDER BY created DESC LIMIT 50")
        if page=="market":
            data["charts"]=[(s,json.loads(e)) for s,e in db.execute("SELECT symbol,evidence FROM market_observations ORDER BY observed DESC LIMIT 8")]
        if page=="portfolio":
            from .portfolio_view import correlation_rows
            data["extra"]=correlation_rows(db,int(time.time()))
        if page=="sources":
            data["extra"]=query(db,"SELECT symbol,source,observed,json_extract(evidence,'$.currency') AS account_currency,json_extract(evidence,'$.tick_size') AS tick_size,json_extract(evidence,'$.tick_loss') AS tick_loss,json_extract(evidence,'$.min_lot') AS min_lot,json_extract(evidence,'$.lot_step') AS lot_step FROM instrument_observations ORDER BY observed DESC LIMIT 50")
        if page=="risk":
            data["extra"]=query(db,"SELECT candidate_id,evidence FROM monetary_estimates ORDER BY candidate_id DESC LIMIT 50")
        if page=="paper":
            data["extra"]=query(db,"SELECT candidate_id,json_extract(state,'$.equity') AS virtual_equity,json_extract(state,'$.position') AS open_position,json_extract(state,'$.drawdown') AS drawdown,json_extract(state,'$.halt') AS halted FROM virtual_accounts ORDER BY candidate_id DESC LIMIT 50")
        if page=="champions":
            data["extra"]=query(db,"SELECT symbol,candidate_id,created FROM research_champions ORDER BY symbol")
        if page=="diagnostics":
            data["extra"]=query(db,"PRAGMA quick_check")
        if page=="workers":
            ctl=Path(str(Path(path).resolve())+".scheduler.sqlite3")
            if ctl.exists():
                with closing(sqlite3.connect(ctl.as_uri()+"?mode=ro",uri=True)) as jobs:
                    data["extra"]=query(jobs,"SELECT symbol,due,state,attempts,heartbeat,detail FROM jobs ORDER BY symbol")
                    for row in data["extra"]["rows"]:
                        if row[2]=="running" and (row[4] is None or time.time()-row[4]>30):
                            row[2]="heartbeat stale"
        return data


def _has(db,name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE name=?",(name,)).fetchone() is not None


def evolution_data(db,page):
    """Strategy Evolution Lab and alert views. Tables appear once the lab has run; absent means nothing recorded."""
    if page=="alerts":
        if not _has(db,"rl_alerts"):
            return {"columns":["kind","artifact","message","created"],"rows":[]}
        return query(db,"SELECT kind,substr(artifact_id,1,12) AS artifact,message,created FROM rl_alerts ORDER BY created DESC LIMIT 100")
    if not _has(db,"rl_states"):
        return {"columns":["artifact","stage","since"],"rows":[]}
    data=query(db,"SELECT substr(s.artifact_id,1,12) AS artifact,s.state AS stage,s.at AS since,substr(s.root_id,1,12) AS lineage FROM rl_states s "
                  "JOIN (SELECT artifact_id,MAX(seq) m FROM rl_states GROUP BY artifact_id) x ON x.artifact_id=s.artifact_id AND x.m=s.seq ORDER BY s.seq DESC LIMIT 100")
    extra={"columns":["rejected artifact","reason","at"],"rows":[]}
    if _has(db,"rl_rejections"):
        extra=query(db,"SELECT substr(artifact_id,1,12) AS rejected_artifact,reason,at FROM rl_rejections ORDER BY seq DESC LIMIT 100")
    data["extra"]=extra
    if _has(db,"pp_watch"):
        data["watch"]=query(db,"SELECT substr(w.artifact_id,1,12) AS artifact,w.symbol,w.state,w.reason,w.frozen_at,(SELECT COUNT(*) FROM pp_trades t WHERE t.artifact_id=w.artifact_id) AS prospective_trades,w.last_issue FROM pp_watch w ORDER BY w.updated DESC LIMIT 50")
    return data


def nav():
    return "<nav>"+" ".join('<a href="/'+k+'">'+html.escape(v)+'</a>' for k,v in PAGES.items())+"</nav>"


def render_page(page,data,search=""):
    if search:
        term=search.casefold()
        data=dict(data)
        for key in ("rows",):
            data[key]=[row for row in data[key] if any(term in str(v).casefold() for v in row)]
        if "extra" in data:
            data["extra"]={**data["extra"],"rows":[row for row in data["extra"]["rows"] if any(term in str(v).casefold() for v in row)]}
        if "watch" in data:
            data["watch"]={**data["watch"],"rows":[row for row in data["watch"]["rows"] if any(term in str(v).casefold() for v in row)]}
        if "charts" in data:
            data["charts"]=[(s,e) for s,e in data["charts"] if term in s.casefold() or term in e["source"].casefold()]
    esc=lambda x:html.escape(str(x))
    def table(d):
        headings="".join("<th>"+esc(x)+"</th>" for x in d["columns"])
        rows="".join("<tr>"+"".join("<td>"+esc(x)+"</td>" for x in row)+"</tr>" for row in d["rows"])
        return '<div class="scroll"><table><thead><tr>'+headings+'</tr></thead><tbody>'+(
            rows or '<tr><td colspan="'+str(len(d["columns"]))+'">No recorded evidence</td></tr>')+'</tbody></table></div>'
    def charts():
        out=[]
        for symbol,e in data.get("charts",[]):
            bars=e["candles"][-80:]
            if not bars:
                continue
            low=min(b["low"] for b in bars); high=max(b["high"] for b in bars)
            scale=max(high-low,1e-9)
            y=lambda p: 10+180*(high-p)/scale
            width=640/len(bars)
            shapes=[]
            for i,b in enumerate(bars):
                x=(i+.5)*width
                color="#62d0ae" if b["close"]>=b["open"] else "#f08a94"
                shapes.append(f'<line x1="{x:.2f}" x2="{x:.2f}" y1="{y(b["high"]):.2f}" y2="{y(b["low"]):.2f}" stroke="{color}"/>')
                shapes.append(f'<rect x="{x-width*.3:.2f}" y="{min(y(b["open"]),y(b["close"])):.2f}" width="{width*.6:.2f}" height="{max(1,abs(y(b["open"])-y(b["close"]))):.2f}" fill="{color}"/>')
            out.append("<h3>"+esc(symbol)+" · "+esc(e["source"])+" · "+esc(e["timeframe_s"])+"s</h3>"+
                       '<svg viewBox="0 0 640 200" role="img" aria-label="Recorded closed candlesticks" style="width:100%;max-width:800px">'+
                       "".join(shapes)+"</svg><p>Last closed UTC epoch "+esc(e["last_closed"])+"</p>")
        return "".join(out)
    notices={"market":"Recorded closed candles and market flow; not live streaming.",
             "portfolio":"Independent virtual accounts and measured aligned return correlations. Not a combined portfolio or real broker exposure.",
             "agents":"Recorded historical exam votes only, not live agent status.",
             "settings":"Read-only settings summary; edit the local manifest to configure research.",
             "paper":"Simulated virtual trades, separate from externally imported paper outcomes.",
             "workers":"Scheduler heartbeat is a recent observation, not a guarantee of live activity.",
             "champions":"Research ranking only; no operational strategy promotion.",
             "evolution":"Lifecycle of every researched strategy version, rejected versions and prospective paper watches. Eligible means a human may review; nothing is promoted.",
             "alerts":"Recorded discovery alerts. Nothing is sent anywhere; real trading is disabled."}
    return ("""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Quorum AI</title><style>body{background:#101b2d;color:#e4ecf4;font:15px system-ui;padding:24px}
a{color:#78e0ed;display:inline-block;padding:8px}nav{background:#1b2b43;padding:8px;border-radius:8px}
.scroll{overflow:auto}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:10px;
border-bottom:1px solid #354962;max-width:550px;overflow-wrap:anywhere;vertical-align:top}p{color:#b3c4d5}</style>
<h1>QUORUM AI</h1><p>Local research · Read only · Orders disabled</p>"""+nav()+"<h2>"+esc(PAGES[page])+"</h2><p>"+esc(notices.get(page,"Recorded research evidence only."))+"</p>"+
    '<form method="get" action="/'+esc(page)+'"><label for="q">Filter recorded evidence</label> <input id="q" name="q" maxlength="100" value="'+esc(search)+'"> <button type="submit">Search</button> <a href="/'+esc(page)+'">Clear</a></form>'+charts()+table(data)+(table(data["extra"]) if "extra" in data else "")+(table(data["watch"]) if "watch" in data else "")+"</html>")
