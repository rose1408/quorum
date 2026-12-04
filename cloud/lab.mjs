// Strategy Evolution Lab: authenticated routes and dashboard page for the Cloudflare Worker.
// The Worker only stores, authorises and displays. Research runs in the Python runner (GitHub Actions); uploaded strategy
// text is data and is never executed here. Every route is private and fails closed. Real trading does not exist.
export const LAB_LIMITS={upload:262144,note:200,nonce:64,nonceWindow:300};
const LANGS={".pine":"pine",".mq5":"mq5",".mqh":"mq5",".json":"json"};
const MARKETS=["XAUUSD","US30","BTCUSD"];
const TF={M5:300};
const BACKOFF=[300,1800,7200,43200],MAX_ATTEMPTS=5;
const H={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"};
const j=(o,s=200,extra={})=>Response.json(o,{status:s,headers:{...H,...extra}});
const safe=async(p,fallback)=>{try{return await (typeof p==="function"?p():p);}catch{return fallback;}};
const hex=async s=>[...new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(s)))].map(b=>b.toString(16).padStart(2,"0")).join("");

// ---- request guards ------------------------------------------------------------------------------------------------
export function sameOrigin(request){
  const o=request.headers.get("Origin"),u=new URL(request.url);
  if(!o||o!==u.origin)return false;
  const site=request.headers.get("Sec-Fetch-Site");
  return !site||site==="same-origin";
}
// Replay protection: every write carries a single-use nonce; a repeat is refused.
export async function consumeNonce(db,nonce,now){
  if(typeof nonce!=="string"||!/^[A-Za-z0-9-]{16,64}$/.test(nonce))return false;
  await db.prepare("DELETE FROM lab_nonces WHERE seen_at<?").bind(now-LAB_LIMITS.nonceWindow*2).run();
  const r=await db.prepare("INSERT OR IGNORE INTO lab_nonces(nonce,seen_at) VALUES (?,?)").bind(nonce,now).run();
  return (r.meta?.changes??r.changes??0)===1;
}
async function readJson(request,max){
  if(!/^application\/json\b/i.test(request.headers.get("Content-Type")||""))return {error:"JSON_REQUIRED",status:415};
  const len=Number(request.headers.get("Content-Length")||"0");
  if(len>max)return {error:"TOO_LARGE",status:413};
  const text=await request.text();
  if(new TextEncoder().encode(text).length>max)return {error:"TOO_LARGE",status:413};
  try{const v=JSON.parse(text);return v&&typeof v==="object"&&!Array.isArray(v)?{value:v}:{error:"BAD_JSON",status:400};}catch{return {error:"BAD_JSON",status:400};}
}
export function validateUpload(b){
  const name=typeof b.filename==="string"?b.filename:"";
  const ext=(name.match(/\.[A-Za-z0-9]+$/)||[""])[0].toLowerCase();
  if(!/^[A-Za-z0-9._ -]{1,80}$/.test(name)||name.includes(".."))return "BAD_FILENAME";
  const language=LANGS[ext];if(!language)return "UNSUPPORTED_FILE_TYPE";
  if(!MARKETS.includes(b.symbol))return "UNSUPPORTED_MARKET";
  if(typeof b.source!=="string"||!b.source.trim())return "EMPTY_SOURCE";
  if(b.source.includes("\u0000")||/[\u0001-\u0008\u000e-\u001f]/.test(b.source))return "BINARY_CONTENT";
  if(new TextEncoder().encode(b.source).length>LAB_LIMITS.upload)return "TOO_LARGE";
  return null;
}

// ---- reads (every table may be absent before the first runner start: degrade, never fail) --------------------------------
export async function overview(db,now,budget){
  const all=async(sql,p=[])=>(await safe(()=>db.prepare(sql).bind(...p).all(),{results:[]})).results??[];
  const [jobs,uploads,strategies,states,rejections,experiments,watches,outbox,datasets,quality,runner,control]=await Promise.all([
    all("SELECT status,COUNT(*) AS n FROM lab_jobs GROUP BY status"),
    all("SELECT upload_id,filename,language,symbol,status,reason,artifact_id,uploaded_at FROM lab_uploads ORDER BY uploaded_at DESC LIMIT 30"),
    all("SELECT artifact_id,root_id,parent_id,filename,symbol,provider,timeframe_seconds,source_sha256,uploaded_at FROM lab_strategies ORDER BY uploaded_at DESC LIMIT 50"),
    all("SELECT s.artifact_id,s.state,s.at,s.evidence FROM rl_states s JOIN (SELECT artifact_id,MAX(seq) AS m FROM rl_states GROUP BY artifact_id) x ON x.m=s.seq ORDER BY s.at DESC LIMIT 100"),
    all("SELECT artifact_id,reason,at,detail FROM rl_rejections ORDER BY seq DESC LIMIT 30"),
    all("SELECT artifact_id,kind,outcome,at,detail FROM rl_experiments ORDER BY seq DESC LIMIT 30"),
    all("SELECT w.artifact_id,w.symbol,w.state,w.reason,w.frozen_at,w.last_ts,w.last_issue,(SELECT COUNT(*) FROM pp_trades t WHERE t.artifact_id=w.artifact_id) AS trades FROM pp_watch w ORDER BY w.updated DESC LIMIT 30"),
    all("SELECT status,COUNT(*) AS n FROM lab_outbox GROUP BY status"),
    all("SELECT dataset_id,symbol,provider,timeframe_seconds,bars,first_ts,last_ts,raw_sha256,imported_at FROM lab_datasets ORDER BY imported_at DESC LIMIT 20"),
    all("SELECT dataset_key,bucket,report_json FROM lab_quality_reports WHERE bucket=(SELECT MAX(bucket) FROM lab_quality_reports) ORDER BY dataset_key"),
    all("SELECT status,heartbeat_at FROM quorum_workers WHERE worker_id='lab-runner'"),
    all("SELECT v FROM lab_control WHERE k='research_paused'")]);
  const parse=s=>{try{return JSON.parse(s);}catch{return null;}};
  const hb=runner[0]?.heartbeat_at??null;
  const stateById=Object.fromEntries(states.map(s=>[s.artifact_id,s.state]));
  return {asOf:now,orders:"DISABLED",research:"ADVISORY_ONLY",
    runner:{status:runner[0]?.status??"NEVER_STARTED",heartbeatAt:hb,ageSeconds:hb?now-hb:null,healthy:hb!==null&&now-hb<900&&runner[0].status!=="STOPPED"},
    paused:control[0]?.v==="1",jobs:Object.fromEntries(jobs.map(x=>[x.status,x.n])),
    uploads,strategies:strategies.map(s=>({...s,state:stateById[s.artifact_id]??"DRAFT"})),
    stages:states.map(s=>({artifactId:s.artifact_id,state:s.state,at:s.at,evidence:parse(s.evidence)})),
    rejected:rejections.map(r=>({...r,detail:parse(r.detail)})),experiments:experiments.map(r=>({...r,detail:parse(r.detail)})),
    paper:watches.map(w=>({...w,demoEligible:w.state==="REVIEW_ELIGIBLE",note:w.state==="REVIEW_ELIGIBLE"?"Eligible for HUMAN review of a supervised demo test; not a trade instruction.":null})),
    outbox:Object.fromEntries(outbox.map(x=>[x.status,x.n])),datasets,quality:quality.map(q=>({key:q.dataset_key,bucket:q.bucket,report:parse(q.report_json)})),
    budget:budget??null,
    meaning:{historicalResearchSuccess:"Passed training, a one-time holdout, stress and regime gates (not a profit claim).",
      prospectiveDemoEligibility:"Enough post-freeze paper trades, positive after costs and stress; a human must still review."}};
}
export async function strategyDetail(db,id){
  if(!/^[0-9a-f]{64}$/.test(id))return null;
  const one=async(sql,p)=>(await safe(()=>db.prepare(sql).bind(...p).first(),null));
  const all=async(sql,p)=>(await safe(()=>db.prepare(sql).bind(...p).all(),{results:[]})).results??[];
  const s=await one("SELECT * FROM lab_strategies WHERE artifact_id=?",[id]);
  const art=await one("SELECT id,manifest,parent_id FROM evolution_artifacts WHERE id=?",[id]);
  if(!s&&!art)return null;
  const versions=await all("SELECT id,parent_id FROM evolution_artifacts WHERE parent_id=? OR id=?",[id,id]);
  const history=await all("SELECT state,at,evidence FROM rl_states WHERE artifact_id=? ORDER BY seq",[id]);
  return {artifactId:id,original:s?{filename:s.filename,sha256:s.source_sha256,uploadedAt:s.uploaded_at,source:s.source_text}:null,
    manifest:art?(()=>{try{return JSON.parse(art.manifest);}catch{return null;}})():null,parentId:art?.parent_id??null,versions,
    history:history.map(h=>({...h,evidence:(()=>{try{return JSON.parse(h.evidence);}catch{return null;}})()}))};
}
export function exportText(detail){
  const src=detail.original?.source??detail.manifest?.source;if(typeof src!=="string")return null;
  const hdr=["// Quorum research export (read-only evidence, not a trading instruction). Artifact "+detail.artifactId,
    "// Original upload SHA-256: "+(detail.original?.sha256??"n/a (research challenger)"),
    "// TradingView parity: NOT verified unless a TradingView trade-list comparison is recorded for this artifact.",
    "// Real trading is disabled in Quorum."];
  const lines=src.split("\n");
  // keep //@version first, as Pine requires
  return lines[0].startsWith("//@version")?[lines[0],...hdr,...lines.slice(1)].join("\n"):[...hdr,...lines].join("\n");
}

// ---- outbox (the consumer side; mirrors quorum/lab_outbox.py) ------------------------------------------------------------
export async function outboxDue(db,now,limit=20){
  return (await db.prepare("SELECT outbox_id,kind,payload_json,attempts,created_at FROM lab_outbox WHERE status='PENDING' AND next_attempt_at<=? ORDER BY created_at LIMIT ?").bind(now,limit).all()).results??[];
}
export async function outboxAck(db,id,outcome,now,note=""){
  const row=await db.prepare("SELECT status,attempts FROM lab_outbox WHERE outbox_id=?").bind(id).first();
  if(!row)return "UNKNOWN";
  if(row.status==="DELIVERED"||row.status==="DEAD")return row.status;
  const n=row.attempts+1,txt=String(note).slice(0,LAB_LIMITS.note);
  await db.prepare("INSERT OR IGNORE INTO lab_outbox_attempts VALUES (?,?,?,?,?)").bind(id,n,now,outcome,txt).run();
  if(outcome==="DELIVERED"){await db.prepare("UPDATE lab_outbox SET status='DELIVERED',attempts=?,delivered_at=? WHERE outbox_id=?").bind(n,now,id).run();return "DELIVERED";}
  if(n>=MAX_ATTEMPTS){await db.prepare("UPDATE lab_outbox SET status='DEAD',attempts=?,last_error=? WHERE outbox_id=?").bind(n,txt,id).run();return "DEAD";}
  await db.prepare("UPDATE lab_outbox SET attempts=?,last_error=?,next_attempt_at=? WHERE outbox_id=?").bind(n,txt,now+BACKOFF[Math.min(n-1,BACKOFF.length-1)],id).run();
  return "RETRY";
}
export async function dailyReport(db,now){
  const all=async(sql,p=[])=>(await safe(()=>db.prepare(sql).bind(...p).all(),{results:[]})).results??[];
  const states=await all("SELECT s.state AS state,COUNT(*) AS n FROM rl_states s JOIN (SELECT artifact_id,MAX(seq) AS m FROM rl_states GROUP BY artifact_id) x ON x.m=s.seq GROUP BY s.state");
  const rej=await all("SELECT reason,COUNT(*) AS n FROM rl_rejections GROUP BY reason ORDER BY n DESC LIMIT 5");
  const sent=await all("SELECT kind,status,COUNT(*) AS n FROM lab_outbox WHERE created_at>=? GROUP BY kind,status",[now-86400]);
  return {asOf:now,orders:"DISABLED",strategiesByStage:Object.fromEntries(states.map(s=>[s.state,s.n])),topRejections:rej,notificationsLast24h:sent,
    note:"Most days nothing qualifies; that is the filters working. Research evidence only."};
}

// ---- routes --------------------------------------------------------------------------------------------------------------
export async function labRoute(request,env,ctx,{authorizeOwner,authorizeAutomation=async()=>false,budget=async()=>null,now=()=>Math.floor(Date.now()/1000)}){
  const url=new URL(request.url),path=url.pathname;
  if(path!=="/lab"&&!path.startsWith("/api/lab/"))return null;
  const db=env.RESEARCH_DB,t=now();
  const automationPaths=path==="/api/lab/outbox/pending"||path==="/api/lab/outbox/ack"||path==="/api/lab/report/daily";
  const ok=(await authorizeOwner(request,env,ctx))||(automationPaths&&await authorizeAutomation(request,env,ctx));
  if(!ok)return j({error:"OWNER_AUTH_REQUIRED"},403);
  if(path==="/lab"&&request.method==="GET")return new Response(LAB_PAGE,{headers:{...H,"Content-Type":"text/html; charset=utf-8",
    "Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"}});
  try{
    if(request.method==="GET"){
      if(path==="/api/lab/overview")return j(await overview(db,t,await budget()));
      if(path==="/api/lab/strategy"||path==="/api/lab/export"){
        const d=await strategyDetail(db,url.searchParams.get("id")||"");if(!d)return j({error:"NOT_FOUND"},404);
        if(path==="/api/lab/strategy")return j(d);
        const text=exportText(d);if(!text)return j({error:"NO_SOURCE"},404);
        return new Response(text,{headers:{...H,"Content-Type":"text/plain; charset=utf-8","Content-Disposition":"attachment; filename=\"quorum-"+d.artifactId.slice(0,12)+".pine\""}});
      }
      if(path==="/api/lab/outbox/pending")return j({items:await outboxDue(db,t),asOf:t});
      if(path==="/api/lab/report/daily")return j(await dailyReport(db,t));
      return j({error:"NOT_FOUND"},404);
    }
    if(request.method!=="POST")return j({error:"METHOD_NOT_ALLOWED"},405);
    // Writes: same-origin browser calls only (owner), or the authenticated automation for outbox acknowledgements.
    const isAck=path==="/api/lab/outbox/ack";
    if(!isAck&&!sameOrigin(request))return j({error:"CROSS_ORIGIN_REFUSED"},403);
    const body=await readJson(request,path==="/api/lab/upload"?LAB_LIMITS.upload+4096:4096);
    if(body.error)return j({error:body.error},body.status);
    const b=body.value;
    if(!isAck&&!await consumeNonce(db,request.headers.get("X-Quorum-Nonce"),t))return j({error:"REPLAY_OR_MISSING_NONCE"},409);
    if(path==="/api/lab/upload"){
      const bad=validateUpload(b);if(bad)return j({error:bad},422);
      const id=await hex(["pine",b.symbol,b.source].join("\u0000")),language=LANGS[(b.filename.match(/\.[A-Za-z0-9]+$/)[0]).toLowerCase()];
      const r=await db.prepare("INSERT OR IGNORE INTO lab_uploads(upload_id,filename,language,source_text,symbol,provider,timeframe_seconds,uploaded_at,uploaded_by) VALUES (?,?,?,?,?,?,?,?,?)")
        .bind(id,b.filename,language,b.source,b.symbol,"BIQUOTE_AGGREGATE",TF.M5,t,"owner").run();
      const fresh=(r.meta?.changes??r.changes??0)===1;
      return j({uploadId:id,status:fresh?"PENDING_VALIDATION":"ALREADY_UPLOADED",note:"Validation and research run in the cloud runner; the original is preserved unmodified."},fresh?201:200);
    }
    if(path==="/api/lab/control"){
      if(b.action!=="pause"&&b.action!=="resume")return j({error:"BAD_ACTION"},422);
      await db.prepare("INSERT INTO lab_control(k,v,updated_at,updated_by) VALUES ('research_paused',?,?,'owner') ON CONFLICT(k) DO UPDATE SET v=excluded.v,updated_at=excluded.updated_at,updated_by=excluded.updated_by").bind(b.action==="pause"?"1":"0",t).run();
      return j({paused:b.action==="pause"});
    }
    if(path==="/api/lab/outbox/test"){
      const key=await hex("test|"+t+"|"+(request.headers.get("X-Quorum-Nonce")||"")),payload=JSON.stringify({kind:"TEST_NOTIFICATION",message:"Quorum test notification. If you received this, delivery works. No action needed.",orders_enabled:false});
      await db.prepare("INSERT OR IGNORE INTO lab_outbox(outbox_id,kind,dedupe_key,cooldown_key,evidence_ref,payload_json,next_attempt_at,created_at) VALUES (?,?,?,?,?,?,?,?)").bind(key.slice(0,24),"TEST_NOTIFICATION",key,"TEST","test",payload,t,t).run();
      return j({queued:key.slice(0,24)},201);
    }
    if(isAck){
      if(typeof b.outbox_id!=="string"||!/^[0-9a-f]{24}$/.test(b.outbox_id)||(b.outcome!=="DELIVERED"&&b.outcome!=="FAILED"))return j({error:"BAD_ACK"},422);
      return j({status:await outboxAck(db,b.outbox_id,b.outcome,t,b.note??"")});
    }
    return j({error:"NOT_FOUND"},404);
  }catch(e){return j({error:"LAB_UNAVAILABLE_OR_SCHEMA_NOT_APPLIED"},503);}
}

export const LAB_PAGE=`<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Quorum Strategy Evolution Lab</title>
<style>:root{color-scheme:dark;--bg:#0b1220;--panel:#131f31;--b:#283a52;--m:#a8b9cf;--t:#55dfc4;--g:#f4c77b;--r:#ff8d93}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:#edf4ff;font:15px/1.5 system-ui,sans-serif}main{max-width:1100px;margin:0 auto;padding:20px}h1{font-size:24px;margin:0}h2{font-size:16px;margin:0 0 8px}.p{background:var(--panel);border:1px solid var(--b);border-radius:12px;padding:14px;margin:12px 0}.m{color:var(--m)}.ok{color:var(--t)}.w{color:var(--g)}.bad{color:var(--r)}table{border-collapse:collapse;width:100%;font-size:13px}th,td{border-bottom:1px solid var(--b);padding:6px;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{color:var(--m)}button,input,select,textarea{font:inherit;color:inherit;background:#182a40;border:1px solid var(--b);border-radius:8px;padding:8px}button{cursor:pointer}textarea{width:100%;min-height:120px;font-family:ui-monospace,monospace;font-size:12px}a{color:var(--t)}.row{display:flex;gap:8px;flex-wrap:wrap;margin:8px 0}</style></head><body><main>
<h1>Strategy Evolution Lab</h1><p class="m">Research and paper testing only. No orders are ever placed. <a href="/dashboard">Back to dashboard</a></p>
<div class="p" id="status">Loading…</div>
<div class="p"><h2>Upload a strategy</h2><div class="row"><input id="fn" placeholder="file name, e.g. my_rule.pine" size="28"><select id="sym"><option>XAUUSD</option><option>US30</option><option>BTCUSD</option></select><button id="up">Upload</button><button id="pause">Pause research</button><button id="resume">Resume research</button><button id="test">Send test notification</button></div><textarea id="src" placeholder="Paste Pine v5 source (max 256 KB). Only the safe Pine subset is interpreted; anything else is rejected with a reason. Uploaded code is never executed."></textarea><div id="msg" class="m"></div></div>
<div class="p"><h2>Strategies and research stage</h2><div id="strat"></div></div>
<div class="p"><h2>Uploads and validation</h2><div id="uploads"></div></div>
<div class="p"><h2>Prospective paper testing</h2><div id="paper"></div></div>
<div class="p"><h2>Rejected history</h2><div id="rej"></div></div>
<div class="p"><h2>Recent experiments</h2><div id="exp"></div></div>
<div class="p"><h2>Datasets and data quality</h2><div id="data"></div></div>
<div class="p"><h2>Jobs, runner health and quota</h2><div id="ops"></div></div>
<script>
const $=id=>document.getElementById(id),esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const when=t=>t?new Date(t*1000).toISOString().replace("T"," ").slice(0,16)+"Z":"-";
const tbl=(h,rows)=>rows.length?"<table><tr>"+h.map(x=>"<th>"+x+"</th>").join("")+"</tr>"+rows.map(r=>"<tr>"+r.map(c=>"<td>"+c+"</td>").join("")+"</tr>").join("")+"</table>":'<span class="m">Nothing yet.</span>';
async function post(path,body){const r=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json","X-Quorum-Nonce":crypto.randomUUID()},body:JSON.stringify(body)});return {s:r.status,b:await r.json().catch(()=>({}))};}
async function load(){
  const r=await fetch("/api/lab/overview");if(!r.ok){$("status").textContent="Cannot load ("+r.status+"). If this is the first use, the lab tables may not be applied yet.";return;}
  const d=await r.json(),run=d.runner;
  $("status").innerHTML='Runner: <b class="'+(run.healthy?"ok":"bad")+'">'+esc(run.status)+"</b> (last heartbeat "+(run.ageSeconds==null?"never":Math.round(run.ageSeconds/60)+" min ago")+"). Research "+(d.paused?'<b class="w">PAUSED</b>':"running")+". Orders: "+esc(d.orders)+".";
  $("strat").innerHTML=tbl(["Strategy","Market","Stage","Original SHA-256","Uploaded",""],d.strategies.map(s=>[esc(s.filename),esc(s.symbol),esc(s.state),esc(s.source_sha256.slice(0,12)),when(s.uploaded_at),'<a href="/api/lab/export?id='+s.artifact_id+'">verified export</a> · <a href="/api/lab/strategy?id='+s.artifact_id+'">versions</a>']));
  $("uploads").innerHTML=tbl(["File","Market","Status","Reason","When"],d.uploads.map(u=>[esc(u.filename),esc(u.symbol),esc(u.status),esc(u.reason||""),when(u.uploaded_at)]));
  $("paper").innerHTML=tbl(["Strategy","State","Post-freeze trades","Frozen","Note"],d.paper.map(w=>[esc(w.artifact_id.slice(0,12)),esc(w.state+(w.reason?" ("+w.reason+")":"")),w.trades,when(w.frozen_at),esc(w.note||w.last_issue||"")]))+'<p class="m">'+esc(d.meaning.prospectiveDemoEligibility)+"</p>";
  $("rej").innerHTML=tbl(["Strategy","Reason","When"],d.rejected.map(x=>[esc(x.artifact_id.slice(0,12)),esc(x.reason),when(x.at)]));
  $("exp").innerHTML=tbl(["Strategy","Kind","Outcome","When"],d.experiments.map(x=>[esc(x.artifact_id.slice(0,12)),esc(x.kind),esc(x.outcome),when(x.at)]));
  $("data").innerHTML=tbl(["Dataset","Market","Bars","Range","SHA-256 (upload)"],d.datasets.map(x=>[esc(x.dataset_id.slice(0,12)),esc(x.symbol),x.bars,when(x.first_ts)+" → "+when(x.last_ts),esc((x.raw_sha256||"").slice(0,12))]))+tbl(["Live data","Bars","Gaps","Unresolved defects","Qualified from","Verdict","Age (s)"],d.quality.map(q=>[esc(q.key),q.report?.bars,q.report?.gap_total??q.report?.gap_count,q.report?.unresolved_total??"",q.report?.qualified_from?when(q.report.qualified_from):"",esc((q.report?.verdict||"")+(q.report?.reason?" ("+q.report.reason+")":"")),q.report?.age_seconds]));
  const b=d.budget;$("ops").innerHTML="Jobs: "+esc(JSON.stringify(d.jobs))+"<br>Notifications: "+esc(JSON.stringify(d.outbox))+"<br>D1 read budget: "+(b?esc(b.level)+" — "+b.rowsRead+" rows read today ("+esc(JSON.stringify(b.bySource))+"). "+esc(b.coverage||""):"unavailable");
}
$("up").onclick=async()=>{const r=await post("/api/lab/upload",{filename:$("fn").value,symbol:$("sym").value,source:$("src").value});$("msg").textContent=r.s<300?"Accepted for validation: "+r.b.status:"Refused: "+(r.b.error||r.s);load();};
$("pause").onclick=async()=>{await post("/api/lab/control",{action:"pause"});load();};$("resume").onclick=async()=>{await post("/api/lab/control",{action:"resume"});load();};
$("test").onclick=async()=>{const r=await post("/api/lab/outbox/test",{});$("msg").textContent=r.s<300?"Test notification queued. It counts as delivered only once you actually receive it.":"Refused: "+(r.b.error||r.s);load();};
load();setInterval(load,60000);
</script></main></body></html>`;
