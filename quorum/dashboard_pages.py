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
"lab":"Strategy Laboratory","learning":"Continuous Learning","champions":"Champion–Challenger",
"knowledge":"Knowledge Database","forward":"Forward Testing","paper":"Paper Trading",
"portfolio":"Portfolio Intelligence","risk":"Risk and Validation","sources":"Data Sources",
"workers":"Research Workers","diagnostics":"System Diagnostics","settings":"Settings"}


def query(db,sql,args=()):
    cur=db.execute(sql,args)
    return {"columns":[d[0] for d in cur.description],"rows":[list(r) for r in cur.fetchall()]}


def page_data(path,page):
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True)) as db:
        statements={
        "market":"SELECT symbol,source,observed,evidence FROM instrument_observations ORDER BY observed DESC LIMIT 50",
        "agents":"SELECT id,symbol,json_extract(evidence,'$.exam') AS votes FROM research ORDER BY id DESC LIMIT 30",
        "lab":"SELECT id,symbol,json_extract(evidence,'$.candidates') AS experiments FROM research ORDER BY id DESC LIMIT 20",
        "learning":"SELECT id,symbol,json_extract(evidence,'$.adaptation') AS learning_policy FROM research ORDER BY id DESC LIMIT 50",
        "champions":"SELECT champion,challenger,evidence FROM comparisons ORDER BY rowid DESC LIMIT 50",
        "knowledge":"SELECT id,symbol,policy,digest,cutoff,created FROM research ORDER BY id DESC LIMIT 100",
        "forward":"SELECT candidate_id,digest,evidence FROM forward_evidence ORDER BY rowid DESC LIMIT 50",
        "paper":"SELECT candidate_id,opened,closed,evidence FROM virtual_trades ORDER BY closed DESC LIMIT 100",
        "portfolio":"SELECT candidate_id,state FROM virtual_accounts ORDER BY candidate_id DESC LIMIT 50",
        "risk":"SELECT candidate_id,created,reason FROM suspended_candidates ORDER BY created DESC LIMIT 50",
        "sources":"SELECT symbol,bars,cutoff,digest FROM dataset_checkpoint ORDER BY cutoff DESC LIMIT 50",
        "workers":"SELECT symbol,updated,state FROM worker_status ORDER BY symbol",
        "diagnostics":"SELECT created,symbol,message FROM errors ORDER BY created DESC LIMIT 100",
        "settings":"SELECT 'disabled' AS real_orders,'read_only' AS access,'local' AS hosting"}
        data=query(db,statements[page])
        if page=="paper":
            data["extra"]=query(db,"SELECT candidate_id,state FROM virtual_accounts ORDER BY candidate_id DESC LIMIT 50")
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


def nav():
    return "<nav>"+" ".join('<a href="/'+k+'">'+html.escape(v)+'</a>' for k,v in PAGES.items())+"</nav>"


def render_page(page,data):
    esc=lambda x:html.escape(str(x))
    def table(d):
        headings="".join("<th>"+esc(x)+"</th>" for x in d["columns"])
        rows="".join("<tr>"+"".join("<td>"+esc(x)+"</td>" for x in row)+"</tr>" for row in d["rows"])
        return '<div class="scroll"><table><thead><tr>'+headings+'</tr></thead><tbody>'+(
            rows or '<tr><td colspan="'+str(len(d["columns"]))+'">No recorded evidence</td></tr>')+'</tbody></table></div>'
    notices={"market":"Terminal instrument evidence only; chart visualization is not implemented.",
             "portfolio":"Independent virtual accounts, not a combined portfolio or real broker exposure.",
             "agents":"Recorded historical exam votes only, not live agent status.",
             "settings":"Read-only settings summary; edit the local manifest to configure research.",
             "paper":"Simulated virtual trades, separate from externally imported paper outcomes.",
             "workers":"Scheduler heartbeat is a recent observation, not a guarantee of live activity.",
             "champions":"Research ranking only; no operational strategy promotion."}
    return """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Quorum AI</title><style>body{background:#101b2d;color:#e4ecf4;font:15px system-ui;padding:24px}
a{color:#78e0ed;display:inline-block;padding:8px}nav{background:#1b2b43;padding:8px;border-radius:8px}
.scroll{overflow:auto}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:10px;
border-bottom:1px solid #354962;max-width:550px;overflow-wrap:anywhere;vertical-align:top}p{color:#b3c4d5}</style>
<h1>QUORUM AI</h1><p>Local research · Read only · Orders disabled</p>"""+nav()+"<h2>"+esc(PAGES[page])+"</h2><p>"+esc(notices.get(page,"Recorded research evidence only."))+"</p>"+table(data)+(table(data["extra"]) if "extra" in data else "")+"</html>"
