// Unified Quorum AI dashboard (preview route /app). Its only import (vta-runner.mjs) is stripped by the bundler, which defines it at module scope.
// Read-only. Every figure comes from stored production data or an existing endpoint; nothing here places an order,
// and no credential, token, OAuth code or internal account identifier is ever read or returned.
import {vtaSummary} from "./vta-runner.mjs";

// Plain-language explanations for diagnostic codes. The original code is always kept next to the explanation.
export const REASONS={
  NOT_SIGNIFICANT_AFTER_MULTIPLE_TESTING:"The fresh-data result was not strong enough once all related research on this market is counted.",
  STATISTICAL_VALIDITY_NOT_ESTABLISHED:"The fresh-data result cannot be judged reliably (too few trades, extreme skew or unmodelled dependence), so it cannot qualify.",
  TOO_FEW_TRAIN_TRADES:"Too few trades in the training period to judge the idea fairly.",
  TRAIN_NOT_PROFITABLE:"Lost money, or broke even, on the training data.",
  TRAIN_PROFIT_FACTOR_LOW:"Wins did not outweigh losses by enough on the training data.",
  NEIGHBOUR_FRAGILE:"Results collapsed when the settings were nudged slightly, which suggests luck rather than a real edge.",
  NOT_SELECTED_IN_ROUND:"A weaker candidate that was not taken forward in this round.",
  HOLDOUT_NOT_POSITIVE:"Not profitable on the held-back test data.",
  FAILS_TWO_PIP_SPREAD:"Stopped working when a wider trading cost was applied.",
  FAILS_ADVERSE_SLIPPAGE:"Stopped working when slightly worse fills were assumed.",
  NOT_BETTER_THAN_RANDOM_ENTRY:"Did no better than entering at random.",
  NOT_BETTER_THAN_STOP_AWARE_RANDOM_ENTRY:"Did no better than random entries that use the same stops.",
  UNRESOLVED_DEFECTS_AND_TAIL_TOO_SHORT:"The stored candles have unexplained gaps and the clean recent stretch is shorter than the 1,000 candles required.",
  UNRESOLVED_DEFECTS:"The stored candles have unexplained gaps.",
  TAIL_TOO_SHORT:"Not enough clean, gap-free candles yet (1,000 required).",
  NO_DATA:"No usable candles could be loaded for this dataset.",
  ALL_GAPS_EXPLAINED:"Every gap is explained by evidence, so the data is usable.",
  DATA_NOT_QUALIFIED:"The data does not meet the quality bar, so no strategy search was run on it.",
  NO_CANDIDATE:"The search ran but produced no candidate worth testing.",
  FAMILY_EXHAUSTED:"Every idea in this family has already been tried.",
  AWAITING_FRESH_HOLDOUT:"Waiting for new, unseen data before the final test can be run.",
  INSTRUMENT_METADATA_REQUIRED:"Needs verified instrument details (such as tick size) from the broker before it can be tested.",
  REJECTED:"Did not pass the research gates.",
  DEFECTS_BEFORE_QUALIFIED_FROM:"Only the most recent clean stretch of candles can be used; older candles contain defects."
};
const GAP_CLASSES={DAILY_BREAK:"Scheduled daily break",PROVIDER_HAS_NO_DATA:"Provider returned nothing when asked again",UNEXPLAINED_MISSING:"Missing and not explained"};

const MARKETS=[["XAUUSD","XAUUSD (gold)"],["US30","US30"],["BTCUSD","BTCUSD (Bitcoin)"],["STEP_INDEX","Step Index"]];

const parse=s=>{try{return JSON.parse(s);}catch{return null;}};
const compactRound=r=>{
  const x=parse(r.result_json)||{};
  return {kind:r.kind,state:r.status,at:r.updated_at,symbol:x.instrument??null,provider:x.provider??null,tf:x.timeframe_seconds??null,
    status:x.status??null,reason:x.reason??null,candidates:x.candidates_tested??null,screened:x.screened??null,neighbours:x.neighbours_positive??null,
    trainRejections:x.rejected_on_training??null,qualified:x.qualified_bars??null,execution:x.execution??null,loadError:x.dataset_load_error??null,
    diagnostics:x.interpreter_diagnostics??null,raw:String(r.result_json||"").slice(0,1800)};
};

const COUNT_TTL=900,COUNT_CAP=5000,COUNT_MEMO=new WeakMap();
// Bounded (LIMIT) count, deliberately not a full-table COUNT(*). Stored-candle count for streams that no quality assessment covers (the live native cTrader stream). Bounded to the newest COUNT_CAP rows and cached
// 15 minutes per isolate, so it never costs a full-table count and at most about COUNT_CAP rows per stream every 15 minutes.
async function boundedCount(db,s,now){
  const base=db?.[Symbol.for("quorum.rawdb")]??db;   // each request gets a new metered wrapper, so key the cache on the raw handle
  let m=COUNT_MEMO.get(base);if(!m){m=new Map();COUNT_MEMO.set(base,m);}
  const key=s.symbol+":"+s.provider+":"+s.tf,hit=m.get(key);if(hit&&now-hit.at<COUNT_TTL)return hit;   // the cached value is the count object itself
  let v=null;
  try{const r=(await db.prepare("SELECT COUNT(epoch) AS n,MIN(epoch) AS first FROM (SELECT epoch FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY epoch DESC LIMIT ?)").bind(s.symbol,s.provider,s.tf,COUNT_CAP).all()).results?.[0];
    if(r)v={n:r.n,first:r.first,capped:r.n>=COUNT_CAP,at:now};}catch{v=null;}
  m.set(key,v);return v;
}
const DEAD_NOTES=[[/mintick|instrument metadata/i,"The job needed verified instrument details (tick size) that were not attached. Later rounds report this as a blocked requirement instead of failing.","None for the job itself: it is obsolete. Supplying verified broker instrument details is already listed under pending requirements."]];
const deadNote=e=>{for(const [re,t,a] of DEAD_NOTES)if(re.test(e||""))return [t,a];return ["The job used up its retries. The error is kept as evidence.","Review the error text. The runner will not retry this job by itself."];};

// One lean read-only summary. A failed query yields null for that section so the page can say "unavailable" instead of guessing.
// Same idea as lab.mjs: live statuses by index, lifetime DONE per kind cached for DONE_TTL seconds; rounds read per kind from the end of the index.
const DONE_TTL=600,DONE_MEMO=new WeakMap();
async function jobCounts(db,now,q){
  const live=await q("SELECT kind,status,COUNT(*) AS n FROM lab_jobs WHERE status IN ('PENDING','RUNNING','DEAD') GROUP BY kind,status");
  if(live===null)return null;
  const base=db?.[Symbol.for("quorum.rawdb")]??db;let m=typeof base==="object"&&base?DONE_MEMO.get(base):null;
  if(!(m&&now-m.at<DONE_TTL)){const d=await q("SELECT kind,COUNT(*) AS n FROM lab_jobs WHERE status='DONE' GROUP BY kind");if(d===null)return null;m={at:now,rows:d.map(r=>({kind:r.kind,status:"DONE",n:r.n}))};if(typeof base==="object"&&base)DONE_MEMO.set(base,m);}
  return [...live,...m.rows];
}
async function recentRounds(q){
  const parts=await Promise.all(["DISCOVERY_ROUND","RESEARCH_ROUND"].map(k=>q("SELECT kind,status,updated_at,result_json FROM lab_jobs WHERE kind=? AND result_json IS NOT NULL ORDER BY updated_at DESC LIMIT 24",k)));
  if(parts.some(x=>x===null))return null;
  return parts.flat().sort((a,b)=>b.updated_at-a.updated_at).slice(0,24);
}
export async function appData(db,now,budget=null){
  const q=async(sql,...p)=>{try{return (await db.prepare(sql).bind(...p).all()).results??[];}catch{return null;}};
  const [streams,gateway,jobs,rounds,events,workers,vault,rej,dead]=await Promise.all([
    q("SELECT m.symbol,m.provider,m.timeframe_seconds AS tf,c.status,c.last_candle_epoch,c.last_attempt_at,c.last_success_at,c.failure_count FROM quorum_markets m LEFT JOIN quorum_collectors c ON c.symbol=m.symbol AND c.provider=m.provider AND c.timeframe_seconds=m.timeframe_seconds WHERE m.enabled=1 ORDER BY m.symbol,m.provider,m.timeframe_seconds"),
    q("SELECT provider,status,reason,failures,next_probe_at,updated_at FROM quorum_provider_gateway"),
    jobCounts(db,now,q),
    recentRounds(q),
    q("SELECT severity,event_type,COUNT(*) AS n,MAX(created_at) AS last_at FROM quorum_system_events WHERE created_at>? GROUP BY severity,event_type ORDER BY n DESC LIMIT 20",now-86400),
    q("SELECT worker_id,status,heartbeat_at FROM quorum_workers ORDER BY heartbeat_at DESC LIMIT 40"),
    q("SELECT status,updated_at FROM quorum_ct_vault WHERE id=1"),
    q("SELECT reason,COUNT(*) AS n FROM rl_rejections GROUP BY reason ORDER BY n DESC LIMIT 20"),
    q("SELECT kind,attempts,updated_at,error,params_json FROM lab_jobs WHERE status='DEAD' ORDER BY updated_at DESC LIMIT 10")]);
  if(streams)await Promise.all(streams.filter(s=>/CTRADER/.test(s.provider)).map(async s=>{s.stored=await boundedCount(db,s,now);}));
  const nextMidnight=(Math.floor(now/86400)+1)*86400;
  let governance;try{await db.prepare("SELECT 1 FROM rl_identity LIMIT 1").bind().first();governance={mode:"ENFORCING"};}catch(e){governance={mode:/no such table|does not exist/i.test(String(e&&e.message||e))?"NOT_INITIALISED":"UNAVAILABLE"};}
  const unavailable=Object.entries({streams,gateway,jobs,rounds,events,workers,rejections:rej,deadJobs:dead}).filter(([,v])=>v===null).map(([k])=>k);
  return {asOf:now,orders:"DISABLED",governance,unavailable,streams,gateway,jobs,rounds:rounds?rounds.map(compactRound):null,events,
    workers:workers?workers.map(w=>({id:w.worker_id,status:w.status,age:now-w.heartbeat_at})):null,
    deadJobs:dead?dead.map(j=>{let p={};try{p=JSON.parse(j.params_json||"{}");}catch{}return {kind:j.kind,attempts:j.attempts,at:j.updated_at,symbol:p.symbol||null,provider:p.provider||null,tf:p.tf||null,error:String(j.error||"").slice(0,200),note:deadNote(j.error)[0],action:deadNote(j.error)[1]};}):null,
    ctrader:vault&&vault[0]?{status:vault[0].status,updatedAt:vault[0].updated_at}:null,rejections:rej,budget,
    next:{dailyResearchRoundAt:nextMidnight,note:"Research rounds are scheduled once per UTC day per dataset; the runner checks for due work every 10 minutes."},
    markets:MARKETS.map(([symbol,label])=>({symbol,label})),gapClasses:GAP_CLASSES,reasons:REASONS};
}

const HEAD={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"};
const CSP="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'";
const MEMO={v:null,at:0};
export async function appRoute(request,env,ctx,{authorizeOwner,budget=async()=>null,now=()=>Math.floor(Date.now()/1000)}){
  const path=new URL(request.url).pathname;
  if(path!=="/app"&&path!=="/app/"&&path!=="/api/app/summary"&&path!=="/api/app/mtf")return null;
  if(request.method!=="GET")return new Response("Method not allowed",{status:405});
  if(!await authorizeOwner(request,env,ctx)){
    return path.startsWith("/api/")?Response.json({error:"OWNER_AUTH_REQUIRED"},{status:403,headers:HEAD}):new Response("Forbidden",{status:403,headers:HEAD});
  }
  if(path==="/api/app/mtf"){   // MTF Scalper research paper tests: two small reads, only when that tab is open
    try{return Response.json({asOf:now(),tests:await vtaSummary(env.RESEARCH_DB),trading_enabled:false},{headers:HEAD});}
    catch{return Response.json({error:"MTF_RESEARCH_UNAVAILABLE"},{status:503,headers:HEAD});}
  }
  if(path!=="/api/app/summary")return new Response(APP_PAGE,{headers:{...HEAD,"Content-Type":"text/html; charset=utf-8","Content-Security-Policy":CSP}});
  const t=now();
  try{
    if(!(MEMO.v&&t-MEMO.at<60)){const v=await appData(env.RESEARCH_DB,t,await budget());if(v.unavailable.length)return Response.json(v,{headers:HEAD});MEMO.v=v;MEMO.at=t;}   // one set of reads per minute however many tabs are open; a degraded read is shown, flagged and never cached
    return Response.json(MEMO.v,{headers:HEAD});
  }catch{return Response.json({error:"APP_SUMMARY_UNAVAILABLE"},{status:503,headers:HEAD});}
}

// ---- page script (a real function so it can be tested, then serialised into the page) --------------------------------------
function appMain(){
  const TABS=[["overview","Overview"],["markets","Markets"],["discovery","Discovery"],["lab","Strategy Lab"],["mtf","MTF Scalper research"],["reports","Reports"],["system","System"]];
  const MANILA={timeZone:"Asia/Manila",month:"short",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false};
  const STALE_AFTER=300;
  const PROVIDERS={BIQUOTE_AGGREGATE:"Biquote (aggregated)",DERIV_PUBLIC:"Deriv public feed",DERIV_CTRADER_DEMO:"Deriv cTrader demo (native)",CTRADER_DERIV_DEMO_NATIVE:"cTrader desktop export (native snapshot)"};
  const STAGES={DRAFT:["Provisional","amber"],VALIDATED:["Provisional","amber"],BACKTESTED:["Provisional","amber"],STRESS_TESTED:["Research-qualified","blue"],PROSPECTIVE_TESTING:["Research-qualified · paper testing","blue"],REVIEW_ELIGIBLE:["Demo-eligible · human review","green"],ELIGIBILITY_WITHDRAWN:["Eligibility withdrawn","red"],ELIGIBILITY_UNVERIFIED:["Eligibility cannot be verified right now","amber"],REJECTED:["Rejected","red"]};
  // Tracked requirements and owner actions. These are NOT live measurements: they mirror docs/COMPLETION_LEDGER.md and are labelled as such.
  const TRACKED=[
    ["Live cTrader token refresh","Pending until a refresh genuinely becomes due and is observed."],
    ["Step Index swap-charge verification","Pending. The demo history showed no non-zero swap; no new trade will be requested."],
    ["Public vs native feed identity","Unverified. The two feeds are compared and remain different."],
    ["Original Premium Fusion instrument metadata","Pending verified provenance before any broker profile is attached."],
    ["Remaining Exness execution specifications","Pending broker evidence."],
    ["Friday early-close and holiday calendar","Not modelled; needs provider-specific evidence."]
  ];
  const $=id=>document.getElementById(id);
  const el=(tag,props,...kids)=>{const e=document.createElement(tag);if(props)for(const k in props){const v=props[k];if(v===null||v===undefined||v===false)continue;if(k==="class")e.className=v;else if(k==="text")e.textContent=v;else if(k.slice(0,2)==="on")e.addEventListener(k.slice(2),v);else e.setAttribute(k,v===true?"":v);}
    for(const c of kids.flat())if(c!==null&&c!==undefined&&c!==false)e.append(c.nodeType?c:document.createTextNode(String(c)));return e;};
  const clean=s=>String(s??"—").replace(/_/g," ");
  const when=e=>Number.isFinite(e)&&e>0?new Date(e*1000).toLocaleString("en-PH",MANILA)+" Manila":"—";
  const utc=e=>Number.isFinite(e)&&e>0?new Date(e*1000).toISOString().replace("T"," ").slice(0,16)+" UTC":"—";
  const ago=s=>!Number.isFinite(s)?"—":s<90?Math.round(s)+" s ago":s<5400?Math.round(s/60)+" min ago":s<172800?Math.round(s/3600)+" h ago":Math.round(s/86400)+" d ago";
  const num=v=>Number.isFinite(v)?v.toLocaleString("en-US"):"—";
  const badge=(text,tone)=>el("span",{class:"badge "+(tone||"grey"),text});
  const prov=p=>PROVIDERS[p]||clean(p);
  const isNative=p=>p==="DERIV_CTRADER_DEMO"||p==="CTRADER_DERIV_DEMO_NATIVE";
  const reasonText=code=>{const R=(S.sum&&S.sum.reasons)||{};return String(code||"").split(/[,;]\s*/).filter(Boolean).map(c=>R[c.trim()]||clean(c)).join(" ");};
  // Provenance: every card says whether it shows a live measurement, a historical result, hand-maintained ledger text, or nothing available.
  const KIND={live:["LIVE","green","Measured from the production database moments ago."],hist:["HISTORICAL","blue","A result computed on past data. It describes the past and is not a prediction."],ledger:["LEDGER","amber","Maintained by hand in the completion ledger. Not a live measurement."],na:["UNAVAILABLE","grey","Could not be read right now."]};
  const KIND_BY_TITLE={"Active research markets":"live","Latest research activity":"hist","Qualified datasets":"live","Strategies":"live","Native and public provider status":"live","Important pending requirements":"ledger","Owner actions":"live","Next scheduled research":"live","Recent discoveries":"hist","Daily report delivery":"live"};
  const tag=k=>{const x=KIND[k];return x?el("span",{class:"badge "+x[1]+" tag",title:x[2],text:x[0]}):null;};
  const GLOSS={"Stored candles":"Every price bar held in the database, including bars that sit next to gaps.","Qualified candles":"Only the clean, gap-free recent stretch that research is allowed to use. At least 1,000 are required.","Net R":"Profit measured in units of the risk taken per trade. +1R means a win equal to the amount risked.","Drawdown":"The biggest fall from a peak in account value during the test.","ATR 14":"Average True Range over 14 bars: the typical bar size, used to scale stops and costs.","Regime":"A label for current market behaviour, such as trending or ranging.","Holdout net R":"Result on data kept hidden during design and used once at the end.","ATR":"Average True Range: the typical size of a price bar, used to scale stops and costs.","Holdout":"Data kept hidden during design and used once at the end to check the idea was not just fitted to the past.","Neighbour test":"Nudges each setting slightly. A real edge survives; a lucky fit collapses.","Profit factor":"Total wins divided by total losses. Above 1 means wins outweigh losses.","Regime":"A label for current market behaviour, such as trending or ranging.","PHT":"Philippine time (UTC+8), the same as Manila.","Shadow account":"A pretend account that follows a strategy with normalized units. No real money.","Provisional":"Passed early checks only; not yet research-qualified."};
  const term=l=>GLOSS[l]?el("abbr",{title:GLOSS[l],tabindex:"0",class:"term",text:l}):l;
  function card(title,body,extra,kind){const k=kind||KIND_BY_TITLE[title]||null;return el("section",{class:"card"+(extra?" "+extra:"")},title?el("h3",null,title," ",k?tag(k):null):null,body);}
  function kv(rows){const d=el("dl",{class:"kv"});rows.forEach(([k,v])=>d.append(el("dt",null,typeof k==="string"&&GLOSS[k]?term(k):k),el("dd",null,v)));return d;}
  function table(head,rows,cls){const t=el("table",{class:cls||""}),th=el("tr");head.forEach(h=>th.append(el("th",{text:h,scope:"col"})));t.append(el("thead",null,th));
    const tb=el("tbody");rows.forEach(r=>{const tr=el("tr");r.forEach((c,i)=>tr.append(el("td",{"data-label":head[i]||""},c)));tb.append(tr);});t.append(tb);return el("div",{class:"tablewrap"+(cls&&/cards/.test(cls)?" cardwrap":""),tabindex:"0"},t);}
  function details(title,body,open){const d=el("details",open?{open:true}:null,el("summary",{text:title}),el("div",{class:"dbody"},body));return d;}
  function note(text,tone){return el("p",{class:"note "+(tone||"")},text);}
  function raw(text){return el("pre",{class:"raw",text});}

  // ---- data layer: cached per endpoint, never shown as live once older than STALE_AFTER ------------------------------------
  const S={sum:null,lab:null,files:null,daily:null,home:null,research:null,ct:null,at:{},err:{},tab:"overview",sub:null};
  async function get(key,url,force){
    const now=Date.now()/1000;
    if(!force&&S[key]&&S.at[key]&&now-S.at[key]<60)return S[key];
    try{const r=await fetch(url,{cache:"no-store"});if(!r.ok)throw new Error(r.status===403?"Sign-in required (HTTP 403)":"HTTP "+r.status);S[key]=await r.json();S.at[key]=now;S.err[key]=null;}
    catch(e){S.err[key]=e&&e.message||"error";}
    return S[key];
  }
  const stale=key=>!S.at[key]||Date.now()/1000-S.at[key]>STALE_AFTER;
  function freshness(keys){const out=[];keys.forEach(k=>{if(S.err[k])out.push("Could not refresh "+k+" ("+S.err[k]+")"+(S[k]?"; showing the last good copy from "+ago(Date.now()/1000-S.at[k]):""));else if(S[k]&&stale(k))out.push(k+" data is "+ago(Date.now()/1000-S.at[k])+" old");});
    return out.length?el("div",{class:"banner warn",role:"status"},out.join(" · ")):null;}
  const loading=()=>el("p",{class:"note",text:"Loading…"});
  const unavailable=what=>note(what+" is unavailable right now.","warn");

  // ---- derived facts (real data only) ----------------------------------------------------------------------------------------
  function qualityMap(){const m={};((S.lab&&S.lab.quality)||[]).forEach(q=>{m[q.key]=q.report||{};});return m;}
  function streamsFor(sym){return ((S.sum&&S.sum.streams)||[]).filter(s=>s.symbol===sym);}
  function assessedAt(s){const q=((S.lab&&S.lab.quality)||[]).find(x=>x.key===s.symbol+":"+s.provider+":"+s.tf);return q&&Number.isFinite(q.bucket)?q.bucket*3600:null;}
  function qualityFor(s){return qualityMap()[s.symbol+":"+s.provider+":"+s.tf]||null;}
  function collectorTone(s,now){
    if(s.status==null)return ["No collector run yet","grey"];
    const age=s.last_success_at?now-s.last_success_at:null;
    if(s.failure_count>0&&(age===null||age>900))return ["Failing · "+clean(s.status),"red"];
    if(/^(ONLINE|CT_HISTORY_PAGE_STORED)$/.test(s.status))return [clean(s.status),"green"];
    if(/GAP/.test(s.status))return ["Source gap noted","amber"];
    if(/STALE|CLOSED/.test(s.status))return ["Stale or market closed (unverified)","amber"];
    return [clean(s.status),"amber"];
  }
  function overall(){
    const now=Date.now()/1000,reasons=[];let level="green";
    const bump=l=>{if(l==="red")level="red";else if(l==="amber"&&level!=="red")level="amber";};
    if(!S.sum){return {level:"grey",label:"Unknown",reasons:["Summary data not loaded yet."]};}
    const r=S.lab&&S.lab.runner;
    const gone=[...(((S.lab&&S.lab.unavailable)||[])),...(((S.sum&&S.sum.unavailable)||[]))];
    if(gone.length){bump("amber");reasons.push("Some data could not be read ("+[...new Set(gone)].join(", ")+"). Anything shown as unavailable is not zero.");}
    if(r&&r.classification==="DATA_UNAVAILABLE"){bump("amber");reasons.push("Research runner status unavailable: a database read failed.");}
    else if(r){if(!r.healthy){bump("red");reasons.push(r.classification&&r.classification!=="CONTINUOUS_STALE"&&r.classification!=="NEVER_STARTED"?"Research runner: "+r.label+".":"Research runner heartbeat is "+(r.ageSeconds==null?"missing":ago(r.ageSeconds))+".");}}else{bump("amber");reasons.push("Research runner status unavailable.");}
    (S.sum.streams||[]).forEach(s=>{const [t,tone]=collectorTone(s,now);if(tone==="red"){bump("red");reasons.push(clean(s.symbol)+" · "+prov(s.provider)+": "+t);}});
    (S.sum.gateway||[]).forEach(g=>{if(g.status==="OPEN"&&g.failures>0){bump("amber");reasons.push(prov(g.provider)+": circuit open ("+clean(g.reason)+"), retrying "+when(g.next_probe_at)+".");}});
    if(S.sum.budget&&S.sum.budget.level&&S.sum.budget.level!=="NORMAL"){bump("amber");reasons.push("Database read budget level: "+S.sum.budget.level+".");}
    if(S.lab&&S.lab.paused){bump("amber");reasons.push("Research is paused by the owner.");}
    if(!reasons.length)reasons.push("Runner healthy and no collector failures reported.");
    return {level,label:level==="green"?"Healthy":level==="amber"?"Needs attention":level==="red"?"Intervention may be required":"Unknown",reasons};
  }
  function demoEligible(){return ((S.lab&&S.lab.paper)||[]).filter(p=>p.demoEligible);}
  function stageCounts(){const c={};((S.lab&&S.lab.stages)||[]).forEach(s=>{const k=(STAGES[s.state]||[s.state])[0];c[k]=(c[k]||0)+1;});return c;}


  // ---- shared research data (one lazy fetch per stream, cached 60 s) --------------------------------------------------------------
  const STREAMS=[["STEP_INDEX","DERIV_PUBLIC",300,"Step Index · public Deriv · M5"],["STEP_INDEX","DERIV_CTRADER_DEMO",300,"Step Index · native cTrader · M5"],["XAUUSD","BIQUOTE_AGGREGATE",300,"XAUUSD · M5"],["XAUUSD","BIQUOTE_AGGREGATE",900,"XAUUSD · M15"],["US30","BIQUOTE_AGGREGATE",300,"US30 · M5"],["BTCUSD","BIQUOTE_AGGREGATE",300,"BTCUSD · M5"]];
  const research=(sym,prov,tf,force)=>get("r:"+sym+":"+prov+":"+tf,"/api/research?symbol="+encodeURIComponent(sym)+"&provider="+encodeURIComponent(prov)+"&tf="+tf,force);
  const fmt=(v,n=2)=>typeof v==="number"&&Number.isFinite(v)?v.toLocaleString("en-US",{minimumFractionDigits:n,maximumFractionDigits:n}):"—";
  const hm=e=>new Date(e*1000).toLocaleTimeString("en-PH",{timeZone:"Asia/Manila",hour:"2-digit",minute:"2-digit",hour12:false});
  const pj=r=>{try{return r?JSON.parse(r):null;}catch(e){return null;}};
  const post=async(url,body)=>{try{const r=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});let b={};try{b=await r.json();}catch(e){}return {s:r.status,b};}catch(e){return {s:0,b:{error:"network"}};}};
  function svg(tag,attrs,label){const e=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const k in attrs)e.setAttribute(k,attrs[k]);if(label!==undefined)e.textContent=label;return e;}
  // Closed-candle chart: stored bars only, a dashed marker where the stored sequence has a gap (never an invented candle).
  function drawChart(host,ohlcEl,rows,tf,limit,offset){
    host.replaceChildren();const end=Math.max(0,rows.length-offset),sl=rows.slice(Math.max(0,end-limit),end);
    if(!sl.length){host.append(note("No stored closed candles for this stream."));ohlcEl.textContent="";return;}
    const lo0=Math.min(...sl.map(r=>r.low)),hi0=Math.max(...sl.map(r=>r.high)),pad=Math.max((hi0-lo0)*.08,Math.abs(hi0)*.00001),lo=lo0-pad,hi=hi0+pad,L=14,R=765,T=16,B=300,w=(R-L)/sl.length,y=v=>T+(B-T)*(hi-v)/(hi-lo);
    const g=svg("svg",{viewBox:"0 0 850 340",role:"img","aria-label":"Stored closed candles for the selected stream, Manila time"});
    for(let j=0;j<=5;j++){const yy=T+(B-T)*j/5;g.append(svg("line",{x1:L,y1:yy,x2:R,y2:yy,class:"ax"}),svg("text",{x:R+8,y:yy+4,class:"axt"},fmt(hi-(hi-lo)*j/5)));}
    sl.forEach((r,i)=>{const x=L+w*(i+.5),up=r.close>=r.open;
      if(i&&r.epoch-sl[i-1].epoch!==tf)g.append(svg("line",{x1:x-w/2,x2:x-w/2,y1:T,y2:B,class:"gapline"}));
      g.append(svg("line",{x1:x,x2:x,y1:y(r.high),y2:y(r.low),class:up?"cu":"cd"}),svg("rect",{x:x-Math.max(1,w*.3),y:Math.min(y(r.open),y(r.close)),width:Math.max(1,w*.6),height:Math.max(1,Math.abs(y(r.open)-y(r.close))),class:up?"cu f":"cd f"}));
      if(i===0||i===sl.length-1||i%Math.max(1,Math.ceil(sl.length/5))===0)g.append(svg("text",{x:x,y:B+20,class:"axt","text-anchor":i===0?"start":i===sl.length-1?"end":"middle"},hm(r.epoch)));});
    const cross=svg("line",{y1:T,y2:B,class:"cross",visibility:"hidden"});g.append(cross);
    const show=r=>{ohlcEl.textContent=when(r.epoch)+"  ·  O "+fmt(r.open)+"  H "+fmt(r.high)+"  L "+fmt(r.low)+"  C "+fmt(r.close);};show(sl.at(-1));
    const pt=ev=>{const rc=g.getBoundingClientRect(),px=(ev.clientX-rc.left)/rc.width*850,i=Math.max(0,Math.min(sl.length-1,Math.floor((px-L)/w))),x=L+w*(i+.5);cross.setAttribute("x1",x);cross.setAttribute("x2",x);cross.setAttribute("visibility","visible");show(sl[i]);};
    g.addEventListener("pointermove",pt);g.addEventListener("pointerdown",pt);g.addEventListener("pointerleave",()=>{cross.setAttribute("visibility","hidden");show(sl.at(-1));});
    host.append(g);
  }
  function pairsEl(rows){return kv(rows.map(r=>[r[0],r[1]]));}
  function chartPanel(s){
    const box=el("div"),d=el("details",null,el("summary",null,"Price chart and technical details ",tag("live")),el("div",{class:"dbody"},box));let done=false;
    d.addEventListener("toggle",async()=>{
      if(!d.open||done)return;done=true;box.replaceChildren(loading());
      const r=await research(s.symbol,s.provider,s.tf);box.replaceChildren();
      if(!r||!r.candles){done=false;box.append(unavailable("Chart data"));if(S.err["r:"+s.symbol+":"+s.provider+":"+s.tf])box.append(note(S.err["r:"+s.symbol+":"+s.provider+":"+s.tf],"warn"));return;}
      const rows=r.candles,bars=el("select",{"aria-label":"Visible bars"},["30","60","120"].map(v=>el("option",{value:v,text:v+" bars",selected:v==="120"?true:null}))),sl=el("input",{type:"range",min:"0",max:String(Math.max(0,rows.length-30)),value:"0","aria-label":"Scroll back"}),host=el("div",{class:"chart"}),oh=el("p",{class:"note"});
      const redraw=()=>{sl.max=String(Math.max(0,rows.length-Number(bars.value)));drawChart(host,oh,rows,s.tf,Number(bars.value),Math.min(Number(sl.value),Number(sl.max)));};
      bars.addEventListener("change",()=>{sl.value="0";redraw();});sl.addEventListener("input",redraw);
      box.append(el("div",{class:"actions"},bars,el("label",{class:"muted"},"Scroll back ",sl)),host,oh,note("Time axis in Manila. Dashed vertical lines mark gaps in the stored sequence; gaps are never filled with invented candles.","muted"));redraw();
      const a=r.analysis||{};
      box.append(details("Technical observations",pairsEl([["Evidence",clean(a.status)],["Contiguous bars",String(a.contiguous??0)],["SMA 8 / 21",fmt(a.ma8)+" / "+fmt(a.ma21)],["ATR 14",fmt(a.atr14)],["20-bar support / resistance",fmt(a.support)+" / "+fmt(a.resistance)],["Alignment",clean(a.alignment)],["Regime",clean(a.regime)]])));
      const q=r.quality||{};box.append(details("Data quality of the latest stored sample",pairsEl([["Sample bars",String(q.bars??0)],["Contiguous suffix",String(q.contiguous??0)],["Observed gaps",String(q.gaps??0)],["Missing grid intervals (includes sessions)",String(q.missing??0)]])));
      if(r.crossTimeframe)box.append(details("Cross-timeframe consistency (gold)",table(["Comparable M15","Differences","Missing M5 coverage","Status"],[[String(r.crossTimeframe.matched),String(r.crossTimeframe.mismatch),String(r.crossTimeframe.unmatched),clean(r.crossTimeframe.status)]])));
      box.append(details("Provider session calendar evidence",(r.calendar||[]).length?table(["UTC date","Opening times","Closing times","Observed"],r.calendar.map(x=>{const p=pj(x.evidence_json);return [x.utc_date,(p&&p.opens||[]).join(", "),(p&&p.closes||[]).join(", "),when(x.observed_at)];})):note("No verified provider schedule received. A missing calendar does not imply a closure.","muted")));
      box.append(details("Latest closed candles",table(["Closed bar","Open","High","Low","Close"],rows.slice(-15).reverse().map(c=>[when(c.epoch),fmt(c.open),fmt(c.high),fmt(c.low),fmt(c.close)]))));
    });
    return d;
  }
  // Market news (stored high-impact USD releases): used by Markets.
  function newsCard(){
    const H=S.home,up=H&&H.next&&H.next.upcoming;
    return card("Upcoming high-impact USD releases",!(H&&H.next&&H.next.news)?unavailable("Market news"):el("div",null,note((H.next.news.total)+" events stored, "+H.next.news.withActual+" with an official actual. Consensus is frozen at release time. These move gold, US30 and Bitcoin; they do not apply to Step Index.","muted"),
      (up||[]).length?table(["Release","Event","Consensus","Previous","Actual"],up.map(e=>[when(e.release_at),e.title,e.forecast_text||"—",e.previous_text||"—",e.actual_text||"—"])):note("No upcoming high-impact release is stored.")),"newscard","live");
  }
  // Advisory Q&A (answers only from stored evidence).
  function advisoryCard(){
    const q=el("input",{type:"text",maxlength:"300",placeholder:"e.g. Is there an edge in the US30 Monday dip?","aria-label":"Question"}),m=el("select",{"aria-label":"Market"},["ALL","STEP_INDEX","XAUUSD","US30","BTCUSD"].map(v=>el("option",{value:v,text:v==="ALL"?"Any market":clean(v)}))),out=el("div");
    const ask=async()=>{if(!q.value.trim())return;out.replaceChildren(loading());try{const r=await fetch("/api/advisory/explain?q="+encodeURIComponent(q.value)+"&market="+encodeURIComponent(m.value),{cache:"no-store"});if(!r.ok)throw new Error("HTTP "+r.status);const j=await r.json();
      out.replaceChildren(...(j.answer||[]).map(t=>el("p",{text:t})),(j.evidence||[]).length?el("p",{class:"muted"},"Evidence: ",(j.evidence||[]).map(e=>e.title+(e.source?" ("+e.source+")":"")).join("; ")):null,(j.caveats||[]).length?el("ul",{class:"plain"},j.caveats.map(c=>el("li",{text:c}))):null,(j.topics||[]).length?el("p",{class:"muted"},"Topics I can explain: "+j.topics.map(t=>t.title).join("; ")):null);}catch(e){out.replaceChildren(unavailable("The advisory answer"));}};
    q.addEventListener("keydown",e=>{if(e.key==="Enter")ask();});
    return card("Ask the advisory",el("div",null,note("Answers come only from evidence Quorum has stored. This is research context, not a trade instruction.","muted"),el("div",{class:"actions"},q,m,el("button",{class:"btn",type:"button",text:"Ask",onclick:ask})),out),"","hist");
  }
  // Historical-data and trade-list importer (same verified, chunked protocol as /lab).
  const hexOf=async u=>[...new Uint8Array(await crypto.subtle.digest("SHA-256",u))].map(b=>b.toString(16).padStart(2,"0")).join("");
  const b64=u=>{let s="";for(let i=0;i<u.length;i+=8192)s+=String.fromCharCode.apply(null,u.subarray(i,i+8192));return btoa(s);};
  function importerCard(){
    const kind=el("select",{"aria-label":"File type"},[["CANDLES","Historical candle data"],["TRADES","TradingView trade list"]].map(x=>el("option",{value:x[0],text:x[1]}))),
      sym=el("select",{"aria-label":"Instrument"},["XAUUSD","US30","BTCUSD","STEP_INDEX"].map(v=>el("option",{value:v,text:clean(v)}))),
      pv=el("input",{type:"text",placeholder:"Provider label, e.g. MT5_EXPORT","aria-label":"Provider label"}),tf=el("select",{"aria-label":"Timeframe"},["M5","M15"].map(v=>el("option",{value:v,text:v}))),
      off=el("input",{type:"text",placeholder:"UTC offset of the file clock, in seconds (0 = UTC)","aria-label":"UTC offset seconds"}),pc=el("select",{"aria-label":"Price convention"},["bid","ask","mid","last","unknown"].map(v=>el("option",{value:v,text:v}))),
      file=el("input",{type:"file",accept:".csv,.txt","aria-label":"File"}),prog=el("progress",{value:"0",max:"1"}),msg=el("p",{class:"note",role:"status"}),list=el("div");
    const loadFiles=async()=>{const d=await get("files","/api/lab/files",true);list.replaceChildren(d&&d.files&&d.files.length?table(["File","Kind","Market","Provider","Pieces","Status","Reason"],d.files.map(x=>[x.filename,x.kind+(x.fixture?" (FIXTURE)":""),clean(x.symbol),x.provider,x.chunks_received+"/"+x.chunk_count,clean(x.status),x.reason?reasonText(x.reason):"—"])):note("No files uploaded yet."));};
    const go=el("button",{class:"btn",type:"button",text:"Upload file",onclick:async()=>{
      const say=t=>{msg.textContent=t;},f=file.files[0];if(!f){say("Choose a file first.");return;}
      const o=Number(off.value);if(off.value.trim()===""||!Number.isInteger(o)){say("Enter the file clock's UTC offset in seconds (0 for UTC). It is required and never guessed.");return;}
      if(!pv.value.trim()){say("Enter a provider label.");return;}
      go.disabled=true;try{
        const buf=new Uint8Array(await f.arrayBuffer()),CH=150000,count=Math.ceil(buf.length/CH),k=kind.value;
        const st=await post("/api/lab/file/start",{kind:k,filename:f.name,size:buf.length,sha256:await hexOf(buf),chunkCount:count,symbol:sym.value,provider:pv.value.trim().toUpperCase(),timeframe:k==="CANDLES"?tf.value:undefined,utcOffsetSeconds:o,priceConvention:k==="CANDLES"?pc.value:undefined});
        if(st.s>=300){say("Refused: "+(st.b.error||st.s));return;}
        if(st.b.status==="ALREADY_UPLOADED"){say("Already uploaded ("+st.b.state+").");await loadFiles();return;}
        prog.max=count;prog.value=0;
        for(let n=0;n<count;n++){const part=buf.subarray(n*CH,Math.min(buf.length,(n+1)*CH));let ok=false,last="";
          for(let a=0;a<4&&!ok;a++){const r=await post("/api/lab/file/chunk",{fileId:st.b.fileId,n:n,sha256:await hexOf(part),data:b64(part)});ok=r.s<300;last=r.b.error||r.s;if(!ok)await new Promise(res=>setTimeout(res,500*(a+1)));}
          if(!ok){say("Stopped at piece "+(n+1)+" of "+count+": "+last+". Re-select the same file and upload again; finished pieces are kept.");return;}
          prog.value=n+1;say("Sent "+(n+1)+" of "+count+" pieces");}
        const fin=await post("/api/lab/file/finish",{fileId:st.b.fileId});
        say(fin.s<300?"Uploaded. The runner will verify, parse and qualify it; the result appears in the table below.":"Not finished: "+(fin.b.error||fin.s));await loadFiles();
      }finally{go.disabled=false;}}});
    loadFiles();
    return card("Import historical candles or a TradingView trade list",el("div",null,note("Large files are sent in small verified pieces. The timezone and price convention are required and never guessed. Tick archives are imported by the runner, not uploaded here.","muted"),
      el("div",{class:"form"},el("label",null,"File type",kind),el("label",null,"Instrument",sym),el("label",null,"Provider label",pv),el("label",null,"Timeframe (candles only)",tf),el("label",null,"UTC offset (seconds)",off),el("label",null,"Price convention (candles only)",pc),el("label",null,"File (.csv or .txt)",file),go,prog,msg),list),"","live");
  }
  // Research evidence for one stream (V12 coverage, experiments, registry, lineage, learning, shadow accounts, rules): lazy and per stream.
  function evidencePanel(kinds){
    const sel=el("select",{"aria-label":"Research stream"},STREAMS.map((x,i)=>el("option",{value:String(i),text:x[3]}))),out=el("div"),
      run=async(force)=>{const x=STREAMS[Number(sel.value)];out.replaceChildren(loading());const r=await research(x[0],x[1],x[2],force);out.replaceChildren();
        if(!r){out.append(unavailable("Research evidence for this stream"));if(S.err["r:"+x[0]+":"+x[1]+":"+x[2]])out.append(note(S.err["r:"+x[0]+":"+x[1]+":"+x[2]],"warn"));return;}
        const fr=freshness(["r:"+x[0]+":"+x[1]+":"+x[2]]);if(fr)out.append(fr);kinds(out,r,x);};
    sel.addEventListener("change",()=>run(false));run(false);
    return el("div",null,el("div",{class:"actions"},el("label",{class:"muted"},"Stream ",sel),el("button",{class:"btn secondary",type:"button",text:"Reload",onclick:()=>run(true)})),out);
  }
  function v12Sections(out,r){
    const v=r.v12||{},cv=v.coverage||{},rg=v.regime||{},m15=v.m15,latest=(v.jobs||[])[0],vd=latest&&latest.decision_json?pj(latest.decision_json):null;
    out.append(details("Historical coverage (V12)",el("div",null,kv([["Stored source candles",String(cv.n??0)],["Observed span (days)",fmt(cv.observedSpanDays)],["Earliest stored",when(cv.first)],["Latest stored",when(cv.last)],["History checkpoint",clean(v.history&&v.history.status)]].concat((cv.targets||[]).map(t=>[t.days+"-day target",t.spanReached?"Span reached · coverage unverified":"Not reached"]))),note("A long calendar span does not prove continuous coverage. Targets are 30, 90 and 365 days.","muted")),true));
    out.append(details("Closed-bar regime",el("div",null,kv([["Regime",clean(rg.regime)],["Volatility",clean(rg.volatility)],["EMA20 / EMA50",fmt(rg.ema20)+" / "+fmt(rg.ema50)],["Hull 21",fmt(rg.hma)],["RSI14 (simple)",fmt(rg.rsi)],["MACD histogram",fmt(rg.hist,4)],["Confirmed M15 direction",m15?(m15.direction===1?"Up":m15.direction===-1?"Down":"Flat"):"Unavailable"]]),note("Same-source completed bars only; no future candles used.","muted"))));
    out.append(details("Exploratory experiments",el("div",null,(v.jobs||[]).length?table(["Cutoff","State","Hypotheses scored","Phase","Forward start"],v.jobs.map(j=>[when(j.cutoff),clean(j.state),String(j.progress),String(j.phase),when(j.forward_start)])):note("Waiting for 210 contiguous closed bars."),
      kv([["Latest candidate",(vd&&vd.variant&&vd.variant.id)||"—"],["Historical qualification",vd?(vd.qualified===true?"Qualified for research only":vd.qualified===false?"Rejected":"Pending"):"Pending"],["Holdout net R",fmt(vd&&vd.holdBase&&vd.holdBase.netR)],["Stressed holdout net R",fmt(vd&&vd.holdStress&&vd.holdStress.netR)],["Prospective net R",fmt(vd&&vd.forwardBase&&vd.forwardBase.netR)]]))));
    out.append(details("Strategy evidence leaderboard",(r.leaderboard||[]).length?table(["Versioned strategy","Windows","Trades","Positive windows","Net R","Stress R","Max stress drawdown","Status"],r.leaderboard.map(x=>[x.id,String(x.windows),String(x.trades),String(x.positiveWindows),fmt(x.netR),fmt(x.stressNetR),fmt(x.maxStressDrawdown*100)+"%",clean(x.status)])):note("No completed evidence yet. No strategy is certified.")));
    const st=r.statistics||{};out.append(details("Statistical audit",kv([["Status",clean(st.status)],["Completed windows",String(st.n??0)],["Variants in sample",String(st.tested??0)],["Mean net R",fmt(st.mean)],["Descriptive standard error",fmt(st.descriptiveSE)]])));
  }
  function researchSections(out,r){
    out.append(details("Strategy registry · generated rule variants",(r.registry||[]).length?table(["Strategy ID","Family","Fast / slow","Lookback","Stop / target","Regime","Registered"],r.registry.map(x=>{const v=pj(x.definition_json)||{};return [x.strategy_id,v.family,fmt(v.fast,0)+" / "+fmt(v.slow,0),fmt(v.lookback,0),fmt(v.stop)+" / "+fmt(v.target),v.regime,when(x.created_at)];})):note("No variants registered yet."),false));
    out.append(details("Research supervisor · resumable jobs",(r.jobs||[]).length?table(["Cutoff","State","Tested / total","Updated"],r.jobs.map(j=>[when(j.cutoff),clean(j.state),(pj(j.scores_json)||[]).length+" / "+(pj(j.variants_json)||[]).length,when(j.updated_at)])):note("Waiting for contiguous bars.")));
    out.append(details("Frozen research lineage",(r.trials||[]).length?table(["Frozen","Forward start","State","Adaptive","Static control"],r.trials.map(t=>{const p=pj(t.plan_json)||{};return [when(t.created_at),when(t.forward_start),clean(t.state),(p.adaptive&&(p.adaptive.variant&&p.adaptive.variant.id||p.adaptive.family))||"None",(p.control&&(p.control.variant&&p.control.variant.id||p.control.family))||"None"];})):note("No frozen trials.")));
    out.append(details("Discovery notifications",(r.discoveries||[]).length?table(["Time","Event","Evidence"],r.discoveries.map(x=>[when(x.created_at),clean(x.event_type),x.message])):note("No discovery events yet.")));
    const done=(r.trials||[]).filter(t=>t.state==="COMPLETED");
    out.append(details("Adaptive vs static control",done.length?table(["Completed","Outcome","Adaptive net R","Control net R","Adaptive drawdown","Control drawdown"],done.map(t=>{const x=pj(t.result_json)||{};return [when(t.completed_at),clean(x.outcome),fmt(x.adaptive&&x.adaptive.netR),fmt(x.control&&x.control.netR),x.adaptive?fmt(x.adaptive.drawdown*100)+"%":"—",x.control?fmt(x.control.drawdown*100)+"%":"—"];})):note("No completed comparison. A single comparison cannot establish a learning edge; nothing is promoted automatically.")));
  }
  function shadowSections(out,r){
    out.append(note("Normalized hypothetical units, not real money, lots or positions.","muted"));
    out.append(details("Persistent shadow accounts · partial exits",(r.shadow||[]).length?table(["Account","State","Equity units","Closed positions","Open position","Next bar"],r.shadow.map(x=>{const a=pj(x.account_json)||{};return [x.id,clean(x.state),fmt(a.equity),String(a.closed??0),a.position?"OPEN · "+fmt(a.position.remaining,4):"None",when(x.next_epoch)];})):note("Awaiting a genuinely future qualifying trial."),true));
    const v=r.v12||{};
    out.append(details("Source-aware risk reservation book",el("div",null,kv([["Realized normalized equity",fmt(v.portfolio&&v.portfolio.realizedEquity)],["Reserved modeled initial loss",fmt(v.portfolio&&v.portfolio.reserved,3)],["Open virtual positions",String((v.portfolio&&v.portfolio.open)??0)]]),(v.book||[]).length?table(["Market","Source","State","Open","Reserve","Equity"],v.book.map(x=>[clean(x.symbol)+" M"+x.tf/60,prov(x.provider),clean(x.state),x.open?"Yes":"No",fmt(x.riskReserve,3),fmt(x.equity)])):note("No active shared-book slot."))));
    out.append(details("Latest simulated trade evidence",(r.paper||[]).length?table(["Bar","Arm","Direction","Entry","Exit","Net R","Equity","Exit reason"],r.paper.map(p=>{const t=pj(p.evidence_json)||{};return [when(p.epoch),p.arm,t.side===1?"Long":t.side===-1?"Short":"—",fmt(t.entry),fmt(t.exit),fmt(t.netR),fmt(t.equity),clean(t.reason)];})):note("No prospective simulated trades recorded.")));
  }
  function rulesSections(out,r){
    const ru=r.rules||{};
    if(!ru.available){out.append(note("Real-rule tables are not installed.","warn"));return;}
    out.append(note("Observational signals only. They come from fixed rules whatever the data quality; they are not data-qualified, not paper tests, and cannot become a champion. A signal is not evidence of profitability.","warn"));
    out.append(details("Rule state",(ru.state||[]).length?table(["Stream","Rule","Bars","Gaps","Status","Last candle","Last signal"],ru.state.map(x=>[clean(x.symbol)+" M"+x.timeframe_seconds/60+" · "+prov(x.provider),clean(x.rule),String(x.bars),String(x.gap_count),clean(x.status),when(x.last_epoch),when(x.last_signal_epoch)])):note("Not evaluated yet."),true));
    out.append(details("Recent signals",(ru.signals||[]).length?table(["Candle","Stream","Side","Rule","Entry","Stop","First target","Timed exit"],ru.signals.map(x=>[when(x.epoch),clean(x.symbol)+" M"+x.timeframe_seconds/60,x.side>0?"Buy":"Sell",clean(x.rule),fmt(x.entry),fmt(x.stop),x.tp1>0?fmt(x.tp1):"—",x.exit_epoch?when(x.exit_epoch):"—"])):note("No signal recorded yet.")));
  }

  // ---- tabs -------------------------------------------------------------------------------------------------------------------
  async function renderOverview(root){
    root.append(loading());
    await Promise.all([get("sum","/api/app/summary"),get("lab","/api/lab/overview")]);
    root.replaceChildren();
    if(!S.sum){root.append(unavailable("Summary"));if(S.err.sum)root.append(note(S.err.sum,"warn"));return;}
    const fr=freshness(["sum","lab"]);if(fr)root.append(fr);
    const ov=overall(),now=Date.now()/1000;
    const gv=S.sum.governance&&S.sum.governance.mode;
    if(gv&&gv!=="ENFORCING")root.append(note(gv==="NOT_INITIALISED"?"Research governance is not initialised: promotion and protected-data access are refused until the governance migration is applied. Market-data collection is unaffected. Owner action: approve the additive governance migration.":"Research governance is unavailable (cannot be read): promotion and protected-data access are refused. Market-data collection is unaffected; this clears by itself when it can be read.","warn"));
    root.append(el("section",{class:"hero "+ov.level},el("div",null,el("div",{class:"eyebrow",text:"Overall system health"}),el("h2",{text:ov.label}),el("ul",{class:"plain"},ov.reasons.map(r=>el("li",{text:r})))),
      el("div",{class:"herometa"},kv([["Orders","Disabled"],["Mode","Advisory research only"],["Updated",when(S.sum.asOf)]]))));
    const grid=el("div",{class:"grid"});
    // active markets
    const rows=[];S.sum.markets.forEach(m=>streamsFor(m.symbol).forEach(s=>{const [t,tone]=collectorTone(s,now);rows.push([m.label,[prov(s.provider),isNative(s.provider)?badge("native","blue"):null],"M"+s.tf/60,s.last_candle_epoch?ago(now-s.last_candle_epoch):"—",badge(t,tone)]);}));
    grid.append(card("Active research markets",rows.length?table(["Market","Provider","TF","Last candle","Collector"],rows,"cards"):note("No enabled markets."),"span2"));
    // research activity
    const rounds=(S.sum.rounds||[]).slice(0,5);
    grid.append(card("Latest research activity",rounds.length?el("ul",{class:"plain"},rounds.map(r=>el("li",null,badge(roundLabel(r)[0],roundLabel(r)[1])," ",clean(r.symbol||"—")+" · "+prov(r.provider)+" · "+ago(now-r.at)))):note("No research rounds recorded yet.")));
    // qualified datasets
    const q=(S.lab&&S.lab.quality)||[],ok=q.filter(x=>x.report&&x.report.verdict==="QUALIFIED"),tail=q.filter(x=>x.report&&x.report.verdict==="QUALIFIED_TAIL_ONLY");
    grid.append(card("Qualified datasets",el("div",null,kv([["Fully qualified",ok.length+" of "+q.length],["Clean recent stretch only",String(tail.length)]]),ok.length?el("ul",{class:"plain"},ok.map(x=>el("li",{text:x.key.replace(/:/g," · ")+" · "+num(x.report.qualified_bars)+" qualified candles"}))):note("No dataset has reached the 1,000-qualified-candle bar yet.","warn"))));
    // strategies
    const sc=stageCounts(),de=demoEligible();
    grid.append(card("Strategies",el("div",null,kv([["Demo-eligible",de.length?String(de.length):"None"],["Research-qualified",String(sc["Research-qualified"]||0)+(sc["Research-qualified · paper testing"]?" (+"+sc["Research-qualified · paper testing"]+" paper testing)":"")],["Provisional",String(sc.Provisional||0)],["Rejected",String(sc.Rejected||0)]]),note("Rejected strategies are never promoted. Demo-eligible only means a human may consider a supervised demo test.",""))));
    // providers
    const pv=[];(S.sum.gateway||[]).forEach(g=>pv.push([prov(g.provider),isNative(g.provider)?badge("native","blue"):badge("public","grey"),badge(g.status==="CLOSED"?"Healthy":"Circuit "+clean(g.status),g.status==="CLOSED"?"green":"amber"),g.failures?g.failures+" recent failures":"No failures"]));
    grid.append(card("Native and public provider status",el("div",null,pv.length?table(["Provider","Kind","Gateway","Failures"],pv):note("No provider gateway rows."),note("Native cTrader and public Deriv are tracked separately and are never merged. Their identity is unverified and they are known to differ."))));
    // pending
    grid.append(card("Important pending requirements",el("div",null,note("Tracked in the completion ledger (not live measurements).","muted"),el("ul",{class:"plain"},TRACKED.map(t=>el("li",null,el("strong",{text:t[0]+": "}),t[1]))))));
    // owner actions
    const act=[];
    if(S.lab&&S.lab.paused)act.push("Research is paused. Resume it from Strategy Lab when ready.");
    if(S.lab&&S.lab.email&&S.lab.email.configured===false)act.push("Email delivery is not configured.");
    ((S.sum.gateway)||[]).forEach(g=>{if(g.status==="OPEN"&&g.failures>=3)act.push(prov(g.provider)+" has failed "+g.failures+" times; check System → Data collectors.");});
    if(S.sum.ctrader&&S.sum.ctrader.status!=="VIEW_ONLY_DEMO_VERIFIED")act.push("Reconnect cTrader from System → cTrader Open API.");
    grid.append(card("Owner actions",act.length?el("ul",{class:"plain"},act.map(a=>el("li",{text:a}))):note("No owner action is required right now.","good")));
    grid.append(card("Next scheduled research",kv([["Next daily round","from "+utc(S.sum.next.dailyResearchRoundAt)+" ("+when(S.sum.next.dailyResearchRoundAt)+")"],["Runner",S.lab&&S.lab.runner?(S.lab.runner.healthy?"Healthy, heartbeat "+ago(S.lab.runner.ageSeconds):"Not healthy"):"—"]])));
    // discoveries
    const rj=(S.sum.rejections||[]).slice(0,4);
    grid.append(card("Recent discoveries",el("div",null,note("No strategy has passed every gate. Most days nothing qualifies; that is the filters working.","muted"),rj.length?el("ul",{class:"plain"},rj.map(r=>el("li",null,el("strong",{text:num(r.n)+"× "}),reasonText(r.reason)))):null)));
    // reports
    const em=S.lab&&S.lab.email;
    grid.append(card("Daily report delivery",em?kv([["Email",em.configured===null?"Not reported yet":em.configured?"Configured":"Not configured"],["Last delivered",em.lastDelivered?when(em.lastDelivered.deliveredAt):"Nothing delivered yet"],["Last error",em.lastError?clean(em.lastError.error):"None"]]):unavailable("Delivery status")));
    root.append(grid);
  }
  function roundLabel(r){
    if(r.status==="REJECTED")return ["Rejected","red"];
    if(r.status==="DATA_NOT_QUALIFIED")return ["Data not qualified","amber"];
    if(r.status==="AWAITING_FRESH_HOLDOUT")return ["Awaiting fresh data","amber"];
    if(r.status==="NO_CANDIDATE"||r.status==="FAMILY_EXHAUSTED")return ["No candidate","grey"];
    if(r.status==="INSTRUMENT_METADATA_REQUIRED")return ["Needs metadata","amber"];
    return [clean(r.status||r.state),"grey"];
  }

  async function renderMarkets(root,sub){
    root.append(loading());
    await Promise.all([get("sum","/api/app/summary"),get("lab","/api/lab/overview"),get("home","/api/home")]);
    root.replaceChildren();
    if(!S.sum){root.append(unavailable("Market data"));return;}
    const fr=freshness(["sum","lab"]);if(fr)root.append(fr);
    root.append(note("Stored candles are every candle held in the database. Qualified candles are only the clean, gap-free recent stretch that research may use (1,000 required). They are different numbers by design.","muted"));
    const now=Date.now()/1000,grid=el("div",{class:"grid wide"});
    S.sum.markets.forEach(m=>{
      const st=streamsFor(m.symbol);
      const body=el("div");
      if(!st.length)body.append(note("No enabled stream."));
      st.forEach(s=>body.append(streamBlock(s,now)));
      const d=el("details",{class:"market",open:sub===m.symbol||null},el("summary",null,el("strong",{text:m.label}),sessionBadge(st,now)),el("div",{class:"dbody"},body));
      d.firstChild.addEventListener("click",()=>{d.dataset.u="1";});d.addEventListener("toggle",()=>{if(d.open&&d.dataset.u)setRoute("markets",m.symbol,true);});
      grid.append(d);
    });
    root.append(grid);
    root.append(newsCard());
  }
  // Historical failures are evidence, not current health: the runner heartbeat and collectors above say how the system is now.
  function deadBlock(){
    const d=S.sum&&S.sum.deadJobs;if(!d)return null;
    if(!d.length)return note("No job has permanently failed.","muted");
    return el("div",null,el("h4",{text:"Historical failures (kept as evidence)"}),
      note("These jobs used up their retries in the past. They do not affect current health, and they are not retried or deleted so the record stays intact.","muted"),
      table(["When","Job","Dataset","Why it failed","Owner action"],d.map(j=>[when(j.at),clean(j.kind)+" · "+j.attempts+" attempts",clean(j.symbol||"—")+" · "+prov(j.provider)+(j.tf?" · M"+j.tf/60:""),el("span",null,j.note," ",el("code",{text:j.error})),j.action]),"cards"));
  }
  function sessionBadge(st,now){
    const q=st.map(qualityFor).find(Boolean);if(!st.length)return badge("No stream","grey");
    const newest=Math.max(...st.map(s=>s.last_candle_epoch||0));const age=now-newest;
    const cal=q&&q.calendar&&!/^none/.test(q.calendar)?q.calendar:null;
    if(age<900)return badge("Trading · data live","green");
    return badge(cal?"Closed or stale · "+ago(age):"Stale · "+ago(age),"amber");
  }
  function streamBlock(s,now){
    const q=qualityFor(s),[ct,tone]=collectorTone(s,now),min=(q&&q.min_qualified_bars)||1000;
    const native=isNative(s.provider);
    const b=el("div",{class:"stream"+(native?" native":"")});
    b.append(el("div",{class:"streamhead"},el("strong",{text:prov(s.provider)+" · M"+s.tf/60}),native?badge("NATIVE cTrader","blue"):badge("Public / aggregated","grey"),badge(ct,tone)));
    const qual=q?q.qualified_bars:null;
    const st=s.stored,at=assessedAt(s);
    const storedTxt=q?num(q.bars):st?(st.capped?num(st.n)+"+ (newest "+num(st.n)+" counted; refreshed every 15 min)":num(st.n)+" (counted "+ago(now-st.at)+")"):"Not available yet";
    const qualTxt=q?num(qual)+" of "+num(min)+" required":"Assessment pending. The research runner has not assessed this live stream yet. That does not mean data is missing: the stored candles above are real.";
    b.append(kv([["Latest candle",s.last_candle_epoch?utc(s.last_candle_epoch)+" · "+ago(now-s.last_candle_epoch):"—"],
      ["Stored candles",storedTxt],
      ["Qualified candles",qualTxt],
      ["Last assessed",q?(at?utc(at)+" · "+ago(now-at):"—"):"No assessment yet"],
      ["Qualification",q?el("span",null,badge(clean(q.verdict),q.verdict==="QUALIFIED"?"green":q.verdict==="QUALIFIED_TAIL_ONLY"?"amber":"red")," ",reasonText(q.reason)):badge("Pending","grey")],
      ["Data freshness",q&&q.age_seconds!=null?"Assessment saw the last candle "+ago(q.age_seconds)+" before it ran":"—"],
      ["Research eligibility",q&&q.verdict==="QUALIFIED"?"Eligible":q?"Not eligible yet: "+reasonText(q.reason):"Not eligible until assessed"],
      ["Broker verification","Not verified (no verified broker metadata attached)"]]));
    if(q){const pct=Math.max(0,Math.min(100,Math.round(100*(qual||0)/min)));
      b.append(el("div",{class:"progress",role:"progressbar","aria-valuemin":"0","aria-valuemax":String(min),"aria-valuenow":String(qual||0),"aria-label":"Qualified candles"},el("span",{style:"width:"+pct+"%"})),el("small",{class:"muted",text:pct+"% of the qualification minimum"}));}
    const gaps=(q&&q.gaps)||[];
    const gd=gaps.length?table(["From","To","Missing","Classification"],gaps.slice(0,40).map(g=>[utc(g.from),utc(g.to),num(g.bars)+" candles",el("span",null,badge(clean(g.class),g.class==="UNEXPLAINED_MISSING"?"amber":"grey")," ",(S.sum.gapClasses||{})[g.class]||""),])):note("No historical gaps recorded.");
    b.append(details("Historical gaps ("+(q?q.gap_total:0)+")",gd));
    b.append(details("Technical details",el("div",null,kv([["Collector status",clean(s.status)],["Last success",when(s.last_success_at)],["Consecutive failures",String(s.failure_count||0)],["Calendar",q?q.calendar:"—"]]),q?raw(JSON.stringify({classes:q.classes,first:q.first,last:q.last,unresolved_total:q.unresolved_total},null,1)):null)));
    b.append(chartPanel(s));
    if(native)b.append(note("Native cTrader candles are kept separate from the public Deriv feed. 301 of 301 overlapping desktop candles matched, which is scoped evidence, not proof the feeds are identical.","muted"));
    return b;
  }

  async function renderDiscovery(root,sub){
    root.append(loading());
    await Promise.all([get("sum","/api/app/summary"),get("lab","/api/lab/overview")]);
    root.replaceChildren();
    if(!S.sum||!S.sum.rounds){root.append(unavailable("Discovery results"));return;}
    const fr=freshness(["sum","lab"]);if(fr)root.append(fr);
    root.append(card("How to read this",el("ul",{class:"plain"},[
      ["Rejected","did not pass the research gates and is never promoted.","red"],["Provisional","passed early checks only.","amber"],["Research-qualified","passed training, holdout, stress and regime gates on history. This is not a profit claim.","blue"],["Demo-eligible","enough forward paper trades; a human may still choose to review it.","green"]].map(x=>el("li",null,badge(x[0],x[2])," ",x[1])))));
    const sc=stageCounts(),de=demoEligible();
    root.append(card("Strategy stages",kv([["Demo-eligible",de.length?String(de.length):"None"],["Research-qualified",String((sc["Research-qualified"]||0)+(sc["Research-qualified · paper testing"]||0))],["Provisional",String(sc.Provisional||0)],["Rejected",String(sc.Rejected||0)]])));
    const rows=S.sum.rounds.map(r=>{const [l,t]=roundLabel(r);return [when(r.at),r.kind==="DISCOVERY_ROUND"?"Discovery":"Research",clean(r.symbol||"—")+" · "+prov(r.provider),badge(l,t),r.candidates!=null?num(r.candidates):"—",r.neighbours||"—",reasonText(r.reason||r.status),
      details("Diagnostic details",el("div",null,kv([["Original code",String(r.reason||r.status||"—")],["Execution",String(r.execution||"—")],["Candidates screened",r.screened==null?"—":String(r.screened)],["Rejected on training",r.trainRejections?Object.entries(r.trainRejections).map(([k,v])=>k+": "+v).join(", "):"—"],["Data load error",r.loadError||"None"]]),raw(r.raw)))];});
    root.append(card("Discovery and research rounds",table(["When","Kind","Dataset","Outcome","Candidates tested","Neighbours positive","What it means","Details"],rows,"cards")));
    const rj=(S.sum.rejections||[]);
    root.append(card("Why candidates were rejected",rj.length?table(["Count","Plain-language reason","Code"],rj.map(r=>[num(r.n),reasonText(r.reason),el("code",{text:r.reason})])):note("No rejections recorded.")));
    const exp=(S.lab&&S.lab.experiments)||[];
    root.append(card("Recent experiments and robustness checks",exp.length?table(["When","Kind","Outcome","Details"],exp.slice(0,15).map(e=>[when(e.at),clean(e.kind),clean(e.outcome),details("Details",raw(JSON.stringify(e.detail,null,1)||""))])):note("No experiments recorded.")));
    const el2=el("div");
    el2.append(note("Strategies eligible for export are downloaded from Strategy Lab. No strategy is currently demo-eligible unless listed above."));
    root.append(advisoryCard());
    root.append(card("Research coverage, regime and experiments (V12)",evidencePanel(v12Sections),"","live"));
    root.append(card("Research registry, lineage and comparisons",evidencePanel(researchSections),"","hist"));
    root.append(card("Qualified and eligible strategies",de.length?table(["Strategy","Market","State"],de.map(p=>[p.artifact_id.slice(0,12),p.symbol,"Eligible for human review of a supervised demo test; not a trade instruction."])):el2));
  }

  async function renderLab(root,sub){
    root.append(loading());
    await Promise.all([get("lab","/api/lab/overview"),get("home","/api/home")]);
    root.replaceChildren();
    const L=S.lab;if(!L){root.append(unavailable("Strategy Lab"));return;}
    const fr=freshness(["lab"]);if(fr)root.append(fr);
    root.append(card("How the Strategy Lab works",el("ol",{class:"plain steps"},[
      "Upload the original TradingView strategy source (Pine). Quorum validates it and stores an unchanged copy.",
      "Quorum checks the data it needs is qualified and that the instrument details (such as tick size) are known.",
      "It backtests on training data only, then stress-tests nearby settings and costs.",
      "Only survivors get one fresh holdout test (it must also pass the multiple-testing policy qp-3, which counts every holdout look on that market across all engines) and then forward paper testing. Both metadata scenarios stay training-only and unverified until the broker is verified.",
      "Nothing here changes your original strategy or places an order."].map(t=>el("li",{text:t})))));
    const blockers=((S.sum&&S.sum.rounds)||[]).filter(r=>r.status==="INSTRUMENT_METADATA_REQUIRED");
    root.append(card("Required metadata and blockers",blockers.length?el("ul",{class:"plain"},blockers.slice(0,3).map(b=>el("li",null,badge("Blocked","amber")," ",reasonText(b.status)+" ("+when(b.at)+")"))):note("No strategy is currently blocked on missing metadata.")));
    // upload
    const fn=el("input",{id:"u-fn",type:"text",placeholder:"strategy.pine","aria-label":"File name"}),sym=el("select",{id:"u-sym","aria-label":"Instrument"},["XAUUSD","US30","BTCUSD","STEP_INDEX"].map(s=>el("option",{value:s,text:clean(s)}))),
      tf=el("select",{id:"u-tf","aria-label":"Timeframe"},[["300","M5"],["900","M15"]].map(x=>el("option",{value:x[0],text:x[1]}))),src=el("textarea",{id:"u-src",rows:"8",placeholder:"Paste the Pine source here","aria-label":"Pine source"}),msg=el("p",{class:"note",id:"u-msg",role:"status"});
    const up=el("button",{class:"btn",text:"Validate and store",onclick:async()=>{up.disabled=true;msg.textContent="Uploading…";try{const r=await fetch("/api/lab/upload",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({filename:fn.value,symbol:sym.value,timeframe:Number(tf.value),source:src.value})});const j=await r.json().catch(()=>({}));msg.textContent=r.ok?"Accepted. Validation will appear under 'Uploads and validation' after the runner processes it.":"Refused: "+(j.error||r.status);S.at.lab=0;}catch(e){msg.textContent="Upload failed.";}up.disabled=false;}});
    root.append(card("Upload a strategy",el("div",{class:"form"},el("label",null,"File name",fn),el("label",null,"Instrument",sym),el("label",null,"Timeframe",tf),el("label",null,"Pine source",src),up,msg)));
    // library
    const lib=L.strategies||[];
    root.append(card("Strategy library",lib.length?table(["Strategy","Market","Stage","Lineage","Original SHA-256","Uploaded","Actions"],lib.map(s=>{const st=STAGES[s.state]||[clean(s.state),"grey"];const ln=s.lineage;return [s.filename,clean(s.symbol),badge(st[0],st[1]),ln?(ln.relation==="SEMANTIC_MATCH"?badge("Shared lineage","amber"):badge("Own lineage","grey")):badge("Not registered","grey"),el("code",{text:s.source_sha256.slice(0,12)}),when(s.uploaded_at),el("span",{class:"actions"},el("button",{class:"link",text:"History",onclick:()=>showStrategy(s.artifact_id)}),el("a",{class:"link",href:"/api/lab/export?id="+s.artifact_id,download:"",text:"Export for cTrader/TradingView"}))];})):note("No strategies uploaded yet."),"strategies"));
    root.append(el("div",{id:"strategy-detail"}));
    // uploads
    root.append(card("Uploads and validation",(L.uploads||[]).length?table(["File","Market","Status","Reason","When"],L.uploads.map(u=>[u.filename,clean(u.symbol),badge(clean(u.status),/ACCEPT|VALID/.test(u.status)?"green":"amber"),u.reason?reasonText(u.reason):"—",when(u.uploaded_at)])):note("No uploads yet.")));
    // experiments / scenario A/B
    const ex=L.experiments||[];
    root.append(card("Experiments, parameter research and Scenario A/B sensitivity",ex.length?table(["When","Kind","Outcome","Details"],ex.slice(0,20).map(e=>[when(e.at),clean(e.kind),clean(e.outcome),details("Details",raw(JSON.stringify(e.detail,null,1)||""))])):note("No experiments recorded.")));
    // paper
    root.append(card("Prospective paper testing",(L.paper||[]).length?table(["Strategy","Market","State","Trades","Note"],L.paper.map(p=>[p.artifact_id.slice(0,12),p.symbol,badge(clean(p.state),p.demoEligible?"green":"blue"),String(p.trades),p.note||clean(p.reason)])):note("No strategy is in forward paper testing.")));
    root.append(card("Rejected history",(L.rejected||[]).length?table(["When","Strategy","Reason"],L.rejected.slice(0,25).map(r=>[when(r.at),r.artifact_id.slice(0,12),el("span",null,reasonText(r.reason)," ",el("code",{text:r.reason}))])):note("Nothing rejected yet.")));
    // control + data import map
    const ctl=el("div",{class:"actions"},el("button",{class:"btn secondary",text:L.paused?"Resume research":"Pause research",onclick:async()=>{await fetch("/api/lab/control",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({action:L.paused?"resume":"pause"})});S.at.lab=0;route();}}),
      el("a",{class:"btn secondary",href:"/lab",text:"Open the classic /lab page"}));
    root.append(card("Research control",el("div",null,ctl,note("Pausing stops new research jobs from being leased. It never touches collection or stored evidence.","muted")),"","live"));
    root.append(importerCard());
    // library of researched ideas from /api/home
    const H=S.home;
    root.append(card("Researched strategy ideas (market advisory)",H?table(["Idea","Market","Status","Verdict"],(H.strategies||[]).map(x=>[x.name,clean(x.market),clean(x.status),x.verdict])):unavailable("Advisory library")));
  }
  async function showStrategy(id){
    const box=$("strategy-detail");box.replaceChildren(loading());
    try{const r=await fetch("/api/lab/strategy?id="+encodeURIComponent(id));if(!r.ok)throw new Error("HTTP "+r.status);const d=await r.json();
      box.replaceChildren(card("Strategy history · "+id.slice(0,12),el("div",null,kv([["Original SHA-256",d.original?d.original.sha256:"n/a"],["Uploaded",d.original?when(d.original.uploadedAt):"—"],["Versions",String((d.versions||[]).length)]]),table(["When","Stage","Evidence"],(d.history||[]).map(h=>[when(h.at),clean(h.state),details("Evidence",raw(JSON.stringify(h.evidence,null,1)||""))])))));}
    catch(e){box.replaceChildren(unavailable("Strategy history"));}
  }

  // MTF Scalper research: paper tests ported from the owner's MTF Scalper study (cloud/vta.mjs). Paper only.
  async function renderMtf(root){
    root.append(loading());
    await get("mtf","/api/app/mtf");
    root.replaceChildren();
    const M=S.mtf;
    if(!M||!Array.isArray(M.tests)){root.append(unavailable("MTF Scalper research"));if(S.err.mtf)root.append(note(S.err.mtf,"warn"));return;}
    const fr=freshness(["mtf"]);if(fr)root.append(fr);
    const money=v=>Number.isFinite(v)?(v>=0?"+$":"-$")+Math.abs(v).toFixed(2):"—",rr=v=>Number.isFinite(v)?(v>=0?"+":"")+v.toFixed(2)+"R":"—";
    const tot=x=>x&&x.trades?x.trades+(x.trades===1?" trade · ":" trades · ")+x.wins+(x.wins===1?" win · ":" wins · ")+rr(x.netR)+" · "+money(x.netUsd):"None yet";
    const STATE={EVALUATED:["Running","green"],OUT_OF_WINDOW:["Waiting for its window","grey"],WARMING_UP:["Warming up","amber"]};
    root.append(card("About these tests",el("div",null,
      note("Paper tests from your MTF Scalper research: four gold (XAUUSD) tests and two US30 tests, run online by Quorum on its own candles. Gold: entry at the signal candle's close, stop checked before target, $0.25 cost per trade, 0.01 lot ($1 per $1 move). No orders are ever placed.","muted"),
      note("Live only: a trade is opened only when its signal candle has just closed (within 15 minutes for M5, 20 for M15). Signals found later, after an outage or a late feed, are never filled in afterwards.","muted"),
      note("Judge each test only after 15 to 30 closed trades, and treat that as a minimum, not proof. Do not change the rules while a test is running.","muted")),"span2","live"));
    const warns=(x)=>{const w=[];if(x.integrity)w.push(note("Integrity warning: "+clean(x.integrity.kind||"UNKNOWN")+". This test's evidence is unreliable and is excluded from any promotion. The recorded trades are not rewritten.","warn"));
      if(x.evaluationError)w.push(note("Evaluation problem: "+clean(x.evaluationError.kind||"EVALUATION_FAILED")+" (it retries automatically; shown until the next success).","warn"));
      if(x.openCount>1)w.push(note(x.openCount+" paper trades are open for this test; the newest is shown.","muted"));return w;};
    for(const x of M.tests){
      const st=x.status&&STATE[x.status.status]||["Not evaluated yet","grey"],o=x.open;
      if(x.kind==="points"){const p=v=>(v>=0?"+":"")+v.toFixed(1)+" pts",a=x.all||{};
        root.append(card(x.label+" · M5",el("div",null,
          note(x.rule==="us30_stretch_fade"?"At each day's close (22:00 UTC futures day): if US30 is 2 standard deviations above its 20-day average, sell; if 2 below, buy. Exit at the next day's close. No stop and no target, as tested. Results are in index points after a 3-point cost.":"Buy US30 at the 16:00 New York close and sell at the next weekday's 09:30 New York open. No stop and no target, as tested. Results are in index points after a 3-point cost.","muted"),
          kv([["Status",badge(st[0],st[1])],["Last candle checked",x.status?when(x.status.last):"—"],["Last entry",x.status&&x.status.lastSignal?when(x.status.lastSignal):"None yet"],
            [x.rule==="us30_stretch_fade"?"All trades":"All nights",a.trades?a.trades+(x.rule==="us30_stretch_fade"?(a.trades===1?" trade · ":" trades · ")+a.wins+" won · ":(a.trades===1?" night · ":" nights · ")+a.wins+" up · ")+p(a.netPoints)+" · "+(a.netPct>=0?"+":"")+a.netPct.toFixed(2)+"%":"None yet"],
            ["Open paper trade",o?(o.side<0?"SELL ":"BUY ")+o.entry.toFixed(1)+" · since "+when(o.entry_epoch):"None"]]),
          (x.recent||[]).length?table(["Entry","Exit","Result"],x.recent.map(t=>[when(t.entry_epoch),when(t.exit_epoch),p(t.r)])):note("No closed paper trade yet."),
          ...warns(x),note("Backtest: "+x.backtest,"muted"),note("Exploratory paper test: it can never become a demo-eligibility candidate.","muted")),"","live"));continue;}
      root.append(card(x.label+" · M"+x.timeframe/60,el("div",null,
        kv([["Status",badge(st[0],st[1])],["Last candle checked",x.status?when(x.status.last):"—"],["Last signal",x.status&&x.status.lastSignal?when(x.status.lastSignal):"None yet"],
          ["Within your $9 risk cap",tot(x.withinCap)],["All trades",tot(x.all)],
          ["Open paper trade",o?(o.side>0?"BUY ":"SELL ")+o.entry.toFixed(2)+" · SL "+o.stop.toFixed(2)+" · TP "+o.target.toFixed(2)+" · risk $"+o.risk_usd.toFixed(2)+" · since "+when(o.entry_epoch):"None"]]),
        (x.recent||[]).length?table(["Entry","Side","Exit","Result"],x.recent.map(t=>[when(t.entry_epoch),t.side>0?"Buy":"Sell",clean(t.status)+" · "+when(t.exit_epoch),rr(t.r)+" · "+money(t.pnl_usd)+(t.fits_cap?"":" (over cap)")])):note("No closed paper trade yet."),
        ...warns(x),note("Backtest: "+x.backtest,"muted"),note("Exploratory paper test: it can never become a demo-eligibility candidate.","muted")),"","live"));
    }
  }
  async function renderReports(root){
    root.append(loading());
    await Promise.all([get("sum","/api/app/summary"),get("lab","/api/lab/overview"),get("daily","/api/lab/report/daily"),get("files","/api/lab/files")]);
    root.replaceChildren();
    const fr=freshness(["sum","lab","daily"]);if(fr)root.append(fr);
    const D=S.daily;
    root.append(card("Daily research report",D?el("div",null,kv([["Generated",when(D.asOf)],["Orders","Disabled"]]),table(["Stage","Strategies"],Object.entries(D.strategiesByStage||{}).map(([k,v])=>[(STAGES[k]||[clean(k)])[0]+" ("+clean(k)+")",String(v)])),(D.topRejections||[]).length?el("ul",{class:"plain"},D.topRejections.map(r=>el("li",null,el("strong",{text:num(r.n)+"× "}),reasonText(r.reason)))):null,note(D.note,"muted")):unavailable("Daily report")));
    const em=S.lab&&S.lab.email;
    root.append(card("Notification and email delivery",em?el("div",null,kv([["Configured",em.configured===null?"Not reported yet":em.configured?"Yes":"No"],["Settings last checked",em.checkedAt?when(em.checkedAt)+(em.stale?" (stale)":""):"—"],["Last delivered",em.lastDelivered?when(em.lastDelivered.deliveredAt):"Nothing delivered yet"],["Last test",em.lastTest?when(em.lastTest.createdAt)+" · "+clean(em.lastTest.status):"No test sent"]]),note(em.configuredNote,em.configured?"good":"warn"),
      (em.recent||[]).length?table(["Queued","Kind","Status","Attempts","Error"],em.recent.map(r=>[when(r.createdAt),clean(r.kind),badge(clean(r.status),r.status==="DELIVERED"?"green":"amber"),String(r.attempts),r.error?clean(r.error):"—"])):null,
      el("button",{class:"btn secondary",text:"Send a test notification",onclick:async()=>{await fetch("/api/lab/outbox/test",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});S.at.lab=0;route();}}),note("A test counts as delivered only once you actually receive it.","muted")):unavailable("Delivery status")));
    const rounds=(S.sum&&S.sum.rounds)||[];
    root.append(card("Discovery results and research history",rounds.length?table(["When","Kind","Dataset","Outcome","Explanation"],rounds.map(r=>{const [l,t]=roundLabel(r);return [when(r.at),r.kind==="DISCOVERY_ROUND"?"Discovery":"Research",clean(r.symbol||"—")+" · "+prov(r.provider),badge(l,t),reasonText(r.reason||r.status)];})):note("No rounds recorded.")));
    const q=(S.lab&&S.lab.quality)||[];
    root.append(card("Dataset quality reports",q.length?table(["Dataset","Stored","Qualified","Verdict","Reason"],q.map(x=>[x.key.replace(/:/g," · "),num(x.report.bars),num(x.report.qualified_bars)+" / "+num(x.report.min_qualified_bars),badge(clean(x.report.verdict),x.report.verdict==="QUALIFIED"?"green":x.report.verdict==="QUALIFIED_TAIL_ONLY"?"amber":"red"),reasonText(x.report.reason)])):note("No quality reports yet.")));
    const ds=(S.lab&&S.lab.datasets)||[];
    root.append(card("Imported datasets",ds.length?table(["Dataset","Provider","Candles","Imported","Identity"],ds.map(d=>[clean(d.symbol)+" M"+d.timeframe_seconds/60,prov(d.provider),num(d.bars),when(d.imported_at),el("code",{text:d.dataset_id.slice(0,12)})])):note("No imported datasets.")));
    root.append(card("Operational acceptance report",note("The operational acceptance ledger is maintained in the repository (docs/COMPLETION_LEDGER.md). It is not served by this app, so nothing is shown here rather than a summary that could drift from it.","muted")));
  }

  async function renderSystem(root,sub){
    root.append(loading());
    await Promise.all([get("sum","/api/app/summary"),get("lab","/api/lab/overview"),get("ct","/api/ctrader/status")]);
    root.replaceChildren();
    if(!S.sum){root.append(unavailable("System data"));return;}
    const fr=freshness(["sum","lab"]);if(fr)root.append(fr);
    const now=Date.now()/1000,sec=(id,title,body,open)=>{const d=el("details",{class:"sec",id:"sys-"+id,open:(sub===id||open)||null},el("summary",{text:title,onclick:()=>{d.dataset.u="1";}}),el("div",{class:"dbody"},body));d.addEventListener("toggle",()=>{if(d.open&&d.dataset.u&&sub!==id)setRoute("system",id,true);});return d;};
    root.append(sec("legacy","Previous dashboards",el("div",null,el("p",{class:"note",text:"The earlier pages are kept as fallbacks. They read the same data and nothing here depends on them."}),el("ul",{class:"plain"},[["/dashboard/home","Previous home dashboard"],["/dashboard/classic","Classic dashboard: all operational detail, collector and runner health, cTrader connection"],["/advisory","Advisory: questions and plain-language explanations"],["/lab","Strategy lab: uploads, evidence and exports"]].map(x=>el("li",null,el("a",{class:"link",href:x[0],text:x[0]})," ",el("span",{class:"muted",text:x[1]}))))),false));
    // broker connections
    root.append(sec("broker","Broker connections",el("div",null,kv([["Deriv cTrader demo (native)",S.sum.ctrader?badge(S.sum.ctrader.status==="VIEW_ONLY_DEMO_VERIFIED"?"Connected · view-only demo":clean(S.sum.ctrader.status),S.sum.ctrader.status==="VIEW_ONLY_DEMO_VERIFIED"?"green":"amber"):badge("Not connected","grey")],["Deriv public feed","Read-only market data"],["Biquote aggregated feed","Read-only market data"],["Exness","No connection; specifications pending verification"],["Trading","Disabled"]]))));
    // cTrader
    const ctStatus=S.ct&&S.ct.status;const row=(S.sum.streams||[]).find(s=>s.provider==="DERIV_CTRADER_DEMO");
    const msg=el("p",{class:"note",id:"ct-msg",role:"status"});
    const CT_OK="https://id.ctrader.com/my/settings/openapi/grantingaccess/";
    const btn=el("button",{class:"btn",text:"Connect cTrader",disabled:!["AWAITING_OWNER_CONSENT","REAUTHORIZATION_REQUIRED"].includes(ctStatus),onclick:async()=>{btn.disabled=true;try{const r=await fetch("/api/ctrader/start",{method:"POST",cache:"no-store",redirect:"error",headers:{"X-Quorum-CT-Start":"1"}});const j=r.ok?await r.json():null;if(!j||typeof j.consent_url!=="string"||!j.consent_url.startsWith(CT_OK))throw new Error("cTrader authorization could not be started.");window.location.assign(j.consent_url);}catch(e){msg.textContent=e.message||"cTrader authorization could not be started.";btn.disabled=false;}}});
    root.append(sec("ctrader","cTrader Open API",el("div",null,kv([["Status",ctStatus?clean(ctStatus):S.err.ct?"Unavailable":"—"],["Scope","View only · demo only"],["Collection",row?(row.status?"Enabled · "+clean(row.status):"Enabled · no run yet"):"Not enabled"],["Trading","Disabled"],["Last collected candle",row&&row.last_candle_epoch?utc(row.last_candle_epoch):"—"]]),el("div",{class:"actions"},btn),msg,note("Opens Spotware's consent page for view-only access to one Deriv demo account. No trading permission and no live account. Tokens and account identifiers are never shown here.","muted"))));
    // collectors
    root.append(sec("collectors","Data collectors",el("div",null,table(["Market","Provider","TF","Status","Last success","Failures"],(S.sum.streams||[]).map(s=>{const [t,tone]=collectorTone(s,now);return [clean(s.symbol),el("span",null,prov(s.provider)," ",isNative(s.provider)?badge("native","blue"):null),"M"+s.tf/60,badge(t,tone),when(s.last_success_at),String(s.failure_count||0)];})),
      note("Provider gateways"),table(["Provider","State","Reason","Failures","Next attempt"],(S.sum.gateway||[]).map(g=>[prov(g.provider),badge(g.status==="CLOSED"?"Healthy":clean(g.status),g.status==="CLOSED"?"green":"amber"),clean(g.reason),String(g.failures),g.next_probe_at>now?when(g.next_probe_at):"Due"]))),true));
    // runner
    const R=S.lab&&S.lab.runner,J=(S.lab&&S.lab.jobs)||{};
    root.append(sec("runner","Research runner",R?el("div",null,kv([["Runner state",R.healthy===null?badge(R.label||"Unavailable","amber"):R.healthy?badge(R.label||"Healthy","green"):badge(R.label||"Not healthy","red")],R.detail&&R.detail.intervalSeconds?["Schedule","every "+Math.round(R.detail.intervalSeconds/3600*10)/10+" h · last started "+when(R.detail.lastStartedAt)+" · next expected "+when(R.detail.nextExpectedAt)]:null,R.detail&&R.detail.intervalSeconds?["Last run",clean(R.detail.lastStop||"running")+" · "+(R.detail.lastDurationSeconds??"—")+" s · ~"+(R.detail.billedMinutesEstimate??"—")+" billed min"]:null,R.detail&&R.detail.intervalSeconds?["Backlog",R.detail.backlogJobs+" pending · oldest "+ago(R.detail.oldestPendingAgeSeconds)]:null,["Last heartbeat",R.heartbeatAt?when(R.heartbeatAt)+" · "+ago(R.ageSeconds):"Never"],["Research",S.lab.paused?"Paused":"Running"],["Jobs by state",(S.lab&&S.lab.jobs===null)?badge("Unavailable","amber"):(Object.entries(J).map(([k,v])=>clean(k)+": "+v).join(" · ")||"None")]]),deadBlock()):unavailable("Runner status")));
    // db
    const B=S.sum.budget||(S.lab&&S.lab.budget);
    root.append(sec("db","Database and resource usage",B?kv([["Read budget level",clean(B.level)],["Reads today",B.reads!=null?num(B.reads):"—"],["Soft daily budget",B.softBudget!=null?num(B.softBudget):"—"],["Day",B.day!=null?String(B.day):"—"]]):unavailable("Resource usage")));
    // scheduled
    root.append(sec("jobs","Scheduled jobs",kv([["Next daily research round","from "+utc(S.sum.next.dailyResearchRoundAt)],["Runner check interval","About every 10 minutes"],["Collector cadence","Every 5 minutes (native collector spaces attempts by 5 minutes)"],["Note",S.sum.next.note]])));
    // notifications
    const em=S.lab&&S.lab.email;
    root.append(sec("notify","Notification delivery",em?kv([["Email",em.configured===null?"Not reported":em.configured?"Configured":"Not configured"],["Queue",(S.lab&&S.lab.outbox===null)?badge("Unavailable","amber"):(Object.entries((S.lab&&S.lab.outbox)||{}).map(([k,v])=>clean(k)+": "+v).join(" · ")||"Empty")],["Last error",em.lastError?clean(em.lastError.error):"None"]]):unavailable("Notification status")));
    // governance
    const GV=S.sum.governance&&S.sum.governance.mode;
    root.append(sec("governance","Research governance",el("div",null,kv([["Shared hypothesis registry",GV==="ENFORCING"?badge("Enforcing","green"):GV==="NOT_INITIALISED"?badge("Not initialised","red"):badge("Unavailable","red")],["Qualification policy","qp-3 · autocorrelation-adjusted test, Bonferroni over every holdout look on the market"],["While not enforcing","Promotion and protected-data access are refused. Market-data collection continues."]]),GV==="NOT_INITIALISED"?note("Owner action: the additive governance migration has not been applied.","warn"):null),GV!=="ENFORCING"));
    // security
    root.append(sec("security","Security and permissions",kv([["Access","Cloudflare Access sign-in required for this page and every API it calls"],["Orders and trading","Disabled everywhere"],["Research mode","Advisory only"],["Secrets","Credentials, tokens, OAuth codes and account identifiers are never displayed"],["Page policy","No external scripts, frames or forms"]])));
    // acceptance
    root.append(sec("acceptance","Operational acceptance",el("div",null,note("Tracked in the completion ledger (not live measurements).","muted"),el("ul",{class:"plain"},TRACKED.map(t=>el("li",null,el("strong",{text:t[0]+": "}),t[1]))))));
    root.append(sec("shadow","Shadow accounts and independent virtual risk",evidencePanel(shadowSections)));
    root.append(sec("rules","Real-rule observations",evidencePanel(rulesSections)));
    // diagnostics
    const diag=el("div",null,el("button",{class:"btn secondary",text:"Load technical diagnostics",onclick:async()=>{diag.replaceChildren(loading());const r=await get("research","/api/research?symbol=STEP_INDEX&provider=DERIV_PUBLIC&tf=300",true);
      if(!r){diag.replaceChildren(unavailable("Diagnostics"));return;}
      diag.replaceChildren(note("Loaded "+when(S.at.research)+". These are the raw collector events and heartbeats.","muted"),table(["When","Severity","Event","Component"],(r.events||[]).map(e=>[when(e.created_at),badge(e.severity,e.severity==="ERROR"?"red":e.severity==="WARNING"?"amber":"grey"),clean(e.event_type),e.component])),table(["Worker","Status","Heartbeat"],(r.workers||[]).map(w=>[w.worker_id,clean(w.status),ago(now-w.heartbeat_at)])));}}),note("Loaded only when requested, to avoid extra database reads.","muted"));
    const ev=S.sum.events||[];
    root.append(sec("diagnostics","Technical diagnostics",el("div",null,ev.length?table(["Event (last 24 h)","Severity","Count","Latest"],ev.map(e=>[clean(e.event_type),e.severity,String(e.n),when(e.last_at)])):note("No events in the last 24 hours."),diag)));
  }

  // ---- router: #/tab/sub, deep links, back/forward, refresh persistence --------------------------------------------------------
  function parseHash(){const p=location.hash.replace(/^#\/?/,"").split("/").filter(Boolean);const t=TABS.some(x=>x[0]===p[0])?p[0]:"overview";return [t,p[1]?decodeURIComponent(p[1]):null];}
  function setRoute(tab,sub,silent){const h="#/"+tab+(sub?"/"+encodeURIComponent(sub):"");if(location.hash!==h){if(silent)history.replaceState(null,"",h);else location.hash=h;}}
  const RENDER={overview:renderOverview,markets:renderMarkets,discovery:renderDiscovery,lab:renderLab,mtf:renderMtf,reports:renderReports,system:renderSystem};
  let seq=0,lastTab=null;
  async function route(){
    const [tab,sub]=parseHash();const switched=lastTab!==null&&lastTab!==tab,keepY=!switched&&lastTab!==null?window.scrollY:null;lastTab=tab;S.tab=tab;S.sub=sub;const my=++seq;
    TABS.forEach(([id])=>{const a=$("tab-"+id);if(a){if(id===tab)a.setAttribute("aria-current","page");else a.removeAttribute("aria-current");}});
    const root=el("div",{class:"view",id:"view","aria-live":"polite"});
    $("main").replaceChildren(root);document.title="Quorum AI · "+TABS.find(x=>x[0]===tab)[1];
    if(switched)window.scrollTo(0,0);
    await RENDER[tab](root,sub);
    if(my!==seq)return;
    if(keepY!==null)window.scrollTo(0,keepY);
    const act=$("tab-"+tab);if(act&&act.scrollIntoView)act.scrollIntoView({block:"nearest",inline:"center"});
    $("updated").textContent=S.sum?"Data as of "+when(S.sum.asOf):"";
    const ov=S.sum?overall():null;const pill=$("pill");pill.textContent=ov?ov.label:"Loading";pill.className="pill "+(ov?ov.level:"grey");
    if(sub){const t=$("sys-"+sub)||document.getElementById("sys-"+sub);if(t&&t.scrollIntoView)t.scrollIntoView({block:"start"});}
  }
  function init(){
    const nav=$("nav");TABS.forEach(([id,label])=>nav.append(el("a",{id:"tab-"+id,href:"#/"+id,text:label})));
    let theme=null;try{theme=localStorage.getItem("quorum-theme");}catch(e){}
    const set=t=>{document.documentElement.setAttribute("data-theme",t);try{localStorage.setItem("quorum-theme",t);}catch(e){}$("theme").textContent=t==="dark"?"Light":"Dark";$("theme").setAttribute("aria-label",t==="dark"?"Switch to light theme":"Switch to dark theme");};
    set(theme||(window.matchMedia&&window.matchMedia("(prefers-color-scheme: light)").matches?"light":"dark"));
    $("theme").addEventListener("click",()=>set(document.documentElement.getAttribute("data-theme")==="dark"?"light":"dark"));
    $("refresh").addEventListener("click",()=>{["sum","lab","files","daily","home","ct"].forEach(k=>{S.at[k]=0;});route();});
    window.addEventListener("hashchange",route);
    // background refresh only while visible; nothing polls while the page is hidden
    setInterval(()=>{if(!document.hidden&&Date.now()/1000-(S.at.sum||0)>=120){S.at.sum=0;S.at.lab=0;route();}},60000);
    document.addEventListener("visibilitychange",()=>{if(!document.hidden&&(stale("sum")||stale("lab")))route();});
    route();
  }
  init();
}

const CSS=":root{color-scheme:dark;--bg:#0b1220;--bg2:#0f1a2e;--card:#121c30;--line:#24324b;--text:#e8eef9;--muted:#9fb0c9;--blue:#5b8def;--blueSoft:#1b2c4d;--green:#34c38f;--greenSoft:#11332a;--amber:#e3a93b;--amberSoft:#3a2d12;--red:#ef6b6b;--redSoft:#3b1a1c;--greySoft:#1b263a;--focus:#8fb4ff}"
+":root[data-theme=light]{color-scheme:light;--bg:#f4f6fa;--bg2:#ffffff;--card:#ffffff;--line:#d6dde9;--text:#14213a;--muted:#55657f;--blue:#2c5fd0;--blueSoft:#e4ecfc;--green:#14825c;--greenSoft:#dff3ea;--amber:#9a6a0a;--amberSoft:#fbf0d8;--red:#b3312f;--redSoft:#fbe3e2;--greySoft:#e8edf5;--focus:#1b4fd6}"
+"*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 Inter,ui-sans-serif,system-ui,-apple-system,'Segoe UI',Roboto,sans-serif}"
+"a{color:var(--blue)}a:focus-visible,button:focus-visible,summary:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible,.tablewrap:focus-visible{outline:2px solid var(--focus);outline-offset:2px}"
+".skip{position:absolute;left:-999px}.skip:focus{left:8px;top:8px;background:var(--card);padding:8px;z-index:9}"
+"header.shell{position:sticky;top:0;z-index:5;background:var(--bg2);border-bottom:1px solid var(--line)}.bar{max-width:1280px;margin:0 auto;padding:10px 16px;display:flex;gap:12px;align-items:center;flex-wrap:wrap}"
+".brand{font-weight:650;font-size:16px;letter-spacing:.2px}.brand span{color:var(--blue)}.spacer{flex:1}.muted{color:var(--muted)}small.muted{display:block}"
+"nav.tabs{display:flex;gap:2px;overflow-x:auto;max-width:1280px;margin:0 auto;padding:0 12px}nav.tabs a{padding:10px 14px;color:var(--muted);text-decoration:none;border-bottom:2px solid transparent;white-space:nowrap;font-weight:500}nav.tabs a:hover{color:var(--text)}nav.tabs a[aria-current=page]{color:var(--text);border-bottom-color:var(--blue)}"
+"main{max-width:1280px;margin:0 auto;padding:18px 16px 60px}h2{font-size:20px;margin:2px 0 8px;font-weight:600}h3{font-size:14px;margin:0 0 10px;font-weight:600}"
+".pill{padding:3px 10px;border-radius:999px;font-size:12px;font-weight:600;border:1px solid var(--line)}.pill.green{background:var(--greenSoft);color:var(--green)}.pill.amber{background:var(--amberSoft);color:var(--amber)}.pill.red{background:var(--redSoft);color:var(--red)}.pill.grey{background:var(--greySoft);color:var(--muted)}"
+".btn,button.link{font:inherit;cursor:pointer}.btn{background:var(--blue);color:#fff;border:0;border-radius:6px;padding:7px 12px;font-weight:550;text-decoration:none;display:inline-block}.btn.secondary{background:var(--greySoft);color:var(--text);border:1px solid var(--line)}.btn:disabled{opacity:.5;cursor:not-allowed}button.link{background:none;border:0;color:var(--blue);padding:0;text-decoration:underline}"
+".grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(330px,1fr))}.grid.wide{grid-template-columns:repeat(auto-fit,minmax(420px,1fr))}.grid{align-items:start}@media(min-width:1000px){.card.span2{grid-column:span 2}}"
+".card,details.market,details.sec{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px;margin:0 0 14px}.grid .card,.grid details.market{margin:0}"
+".hero{border:1px solid var(--line);border-left-width:5px;border-radius:10px;padding:16px;margin-bottom:14px;display:flex;gap:20px;flex-wrap:wrap;justify-content:space-between;background:var(--card)}.hero.green{border-left-color:var(--green)}.hero.amber{border-left-color:var(--amber)}.hero.red{border-left-color:var(--red)}.hero.grey{border-left-color:var(--muted)}"
+".eyebrow{text-transform:uppercase;letter-spacing:.8px;font-size:11px;color:var(--muted)}ul.plain{margin:6px 0 0;padding-left:18px}ul.plain li{margin:3px 0}ol.steps{padding-left:20px}"
+"dl.kv{display:grid;grid-template-columns:minmax(120px,38%) 1fr;gap:5px 12px;margin:0}dl.kv dt{color:var(--muted)}dl.kv dd{margin:0;overflow-wrap:anywhere}"
+".tablewrap{overflow-x:auto;margin:6px 0}table{border-collapse:collapse;width:100%;font-size:13px}th,td{padding:7px 9px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--muted);font-weight:550;white-space:nowrap}"
+".badge{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;font-weight:550}.badge.green{background:var(--greenSoft);color:var(--green)}.badge.amber{background:var(--amberSoft);color:var(--amber)}.badge.red{background:var(--redSoft);color:var(--red)}.badge.blue{background:var(--blueSoft);color:var(--blue)}.badge.grey{background:var(--greySoft);color:var(--muted)}"
+".note{margin:8px 0;color:var(--muted)}.note.warn{color:var(--amber)}.note.good{color:var(--green)}.banner{padding:9px 12px;border-radius:8px;margin-bottom:12px;border:1px solid var(--line)}.banner.warn{background:var(--amberSoft);color:var(--amber)}"
+"details>summary{cursor:pointer;font-weight:550;display:flex;gap:10px;align-items:center;flex-wrap:wrap}.dbody{margin-top:10px}details details{margin-top:8px}details details>summary{font-weight:500;color:var(--muted)}"
+".stream{border:1px solid var(--line);border-radius:8px;padding:12px;margin:10px 0}.stream.native{border-left:4px solid var(--blue)}.streamhead{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:8px}"
+".progress{height:8px;background:var(--greySoft);border-radius:999px;overflow:hidden;margin:8px 0 3px}.progress span{display:block;height:100%;background:var(--blue)}"
+".form{display:grid;gap:10px;max-width:640px}.form label{display:grid;gap:4px;color:var(--muted)}input,select,textarea{font:inherit;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:6px;padding:7px 9px}textarea{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px}"
+"pre.raw{background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:8px;overflow:auto;max-height:260px;font-size:12px}code{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px}.actions{display:flex;gap:12px;flex-wrap:wrap;align-items:center}"
+"@media(max-width:640px){main{padding:12px 10px 50px}.grid,.grid.wide{grid-template-columns:1fr}dl.kv{grid-template-columns:1fr}dl.kv dt{margin-top:6px}.bar{padding:8px 10px}h2{font-size:18px}}"
+".tag{margin-left:6px;font-size:10px;letter-spacing:.04em;vertical-align:middle}abbr.term{text-decoration:underline dotted;cursor:help}abbr.term:focus{outline:2px solid var(--blue);outline-offset:2px}"
+".chart svg{width:100%;height:auto;display:block;touch-action:pan-y}.chart .ax{stroke:var(--line);stroke-width:1}.chart .axt{fill:var(--muted);font-size:11px}.chart .cu{stroke:var(--green)}.chart .cd{stroke:var(--red)}.chart .cu.f{fill:var(--green)}.chart .cd.f{fill:var(--red)}.chart .gapline{stroke:var(--amber);stroke-dasharray:3 3;opacity:.8}.chart .cross{stroke:var(--muted);stroke-dasharray:2 3}.actions input[type=range]{padding:0}"
+"progress{accent-color:var(--blue);width:220px}ul.plain{margin:6px 0;padding-left:18px}"
+".grid>*,.card{min-width:0}main{overflow-x:clip}h4{margin:14px 0 4px;font-size:14px}"
+"nav.tabs a[aria-current=page]{color:var(--text);border-bottom-color:var(--blue);font-weight:650}nav.tabs{scrollbar-width:thin}"
+"@media(max-width:640px){.bar{gap:8px;padding:8px 10px}#updated{display:none}.bar .btn{padding:7px 10px}.brand{font-size:15px}.btn,button.link,input,select,textarea{min-height:44px}nav.tabs a{padding:13px 14px;min-height:44px}summary{min-height:44px;padding:6px 0}.chart svg{touch-action:pan-y}"
+"}"
+"@media(max-width:900px){.cardwrap{overflow:visible}.cardwrap table,.cardwrap tbody,.cardwrap tr,.cardwrap td{display:block;width:100%}.cardwrap thead{position:absolute;left:-9999px}"
+".cardwrap tr{border:1px solid var(--line);border-radius:8px;padding:8px 10px;margin:0 0 10px;background:var(--bg)}.cardwrap td{border:0;padding:3px 0;display:grid;grid-template-columns:38% 1fr;gap:8px}"
+".cardwrap td::before{content:attr(data-label);color:var(--muted);font-size:12px}.cardwrap td:empty{display:none}}"
+":root:not([data-theme=light]) .btn:not(.secondary){color:#0b1220}:root:not([data-theme=light]) .badge.blue{color:#9dbcff}:root[data-theme=light] .badge.green,:root[data-theme=light] .pill.green{color:#0d6a49}:root[data-theme=light] .badge.amber,:root[data-theme=light] .pill.amber{color:#6f4a00}"
+"@media(prefers-reduced-motion:reduce){*{scroll-behavior:auto!important}}";

export const APP_PAGE='<!doctype html><html lang="en" data-theme="dark"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><link rel="icon" href="data:,"><title>Quorum AI</title><style>'+CSS+'</style></head><body>'
+'<a class="skip" href="#main">Skip to content</a><header class="shell"><div class="bar"><div class="brand">Quorum <span>AI</span></div><span id="pill" class="pill grey">Loading</span><span id="updated" class="muted"></span><span class="spacer"></span>'
+'<button id="refresh" class="btn secondary" type="button">Refresh</button><button id="theme" class="btn secondary" type="button">Light</button></div><nav class="tabs" id="nav" aria-label="Sections"></nav></header>'
+'<main id="main" tabindex="-1"></main><script>('+appMain.toString()+')()</script></body></html>';
