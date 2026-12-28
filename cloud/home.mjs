// Home dashboard: what Quorum has, per market, and where to find the researched strategies. No imports (the Worker inlines it).
// Built from stored evidence only. Advisory research and paper trading only; nothing here places an order.

const MARKETS=[["US30","US30","BIQUOTE_AGGREGATE",300],["XAUUSD","XAUUSD (gold)","BIQUOTE_AGGREGATE",300],["BTCUSD","BTCUSD (Bitcoin)","BIQUOTE_AGGREGATE",300],["STEP_INDEX","Step Index","DERIV_PUBLIC",300]];
const pick=(o,k)=>o?.[k]??null;

// strategies: the library; advisory: result of advisoryData (suggestions, live conditions, news, evidence).
export async function homeData(db,now,strategies,advisory,budget=null){
  const q=async(sql,...p)=>{try{return (await db.prepare(sql).bind(...p).all()).results??[];}catch{return [];}};
  const markets=[];
  for(const [symbol,label,provider,tf] of MARKETS){
    const s=(await q("SELECT (SELECT MIN(epoch) FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?) AS first,(SELECT MAX(epoch) FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?) AS last",symbol,provider,tf,symbol,provider,tf))[0]??{};
    const px=(await q("SELECT close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY epoch DESC LIMIT 1",symbol,provider,tf))[0];
    const adv=(advisory?.markets??[]).find(m=>m.symbol===symbol);
    const live=(adv?.live??[]).find(l=>l.timeframe_seconds===tf&&l.status==="OK")??(adv?.live??[]).find(l=>l.status==="OK")??null;
    const lib=strategies.filter(x=>x.market===symbol);
    markets.push({symbol,label,provider,timeframe_seconds:tf,bars:s.last&&s.first?Math.round((s.last-s.first)/tf)+1:0,last_epoch:s.last??null,price:px?.close??null,
      fresh:s.last?now-s.last<1500:false,stance:adv?.stance??null,headline:adv?.headline??null,live,
      researched:lib.length,candidates:lib.filter(x=>x.status==="CANDIDATE").length,watch:lib.filter(x=>x.status==="WATCH").length,noEdge:lib.filter(x=>x.status==="NO_EDGE").length});
  }
  const ruleState=await q("SELECT rule,status,bars,last_epoch,last_signal_epoch FROM quorum_rule_state");
  const signals=await q("SELECT rule,epoch,side,entry,stop,exit_epoch FROM quorum_rule_signals ORDER BY epoch DESC LIMIT 40");
  const evById=Object.fromEntries((advisory?.evidence??[]).map(e=>[e.id,e]));
  const lib=strategies.map(s=>({id:s.id,market:s.market,name:s.name,status:s.status,verdict:s.verdict,rules:s.rules,demo:s.demo,caveats:s.caveats,
    pine:s.pine?`/api/strategy/${s.pine}.pine`:null,
    evidence:s.evidence.map(id=>evById[id]).filter(Boolean).map(e=>({id:e.id,title:e.title,verdict:e.verdict,summary:e.summary})),
    live:s.ruleId?{classification:"OBSERVATIONAL_UNQUALIFIED",state:ruleState.find(r=>r.rule===s.ruleId)??null,lastSignal:signals.find(x=>x.rule===s.ruleId)??null,signals:signals.filter(x=>x.rule===s.ruleId).length}:null}));
  const workers=(await q("SELECT worker_id,status,heartbeat_at FROM quorum_workers ORDER BY heartbeat_at DESC LIMIT 30")).map(w=>{const age=now-w.heartbeat_at;return {id:w.worker_id,status:w.status,age,group:age<2700?"active":age<21600?"idle":"retired"};});
  const events=(await q("SELECT event_type,component,severity,created_at FROM quorum_system_events WHERE created_at>? ORDER BY created_at DESC LIMIT 200",now-86400));
  const evCounts={};for(const e of events)evCounts[e.event_type]=(evCounts[e.event_type]||0)+1;
  const warn=events.filter(e=>e.severity==="WARNING"||e.severity==="ERROR").length;
  const d=new Date(now*1000),daysToSun=(7-d.getUTCDay())%7;
  let nextDip=Date.UTC(d.getUTCFullYear(),d.getUTCMonth(),d.getUTCDate()+daysToSun,23,4)/1000;if(nextDip<=now)nextDip+=7*86400;
  return {asOf:now,markets,strategies:lib,workers,budget,health:{warnings24h:warn,eventTypes:evCounts,workersOnline:workers.filter(w=>w.group==="active").length,workersIdle:workers.filter(w=>w.group==="idle").length,workersRetired:workers.filter(w=>w.group==="retired").length,workers:workers.length},
    next:{mondayDipEntry:nextDip,upcoming:advisory?.news?.upcoming??[],news:{total:advisory?.news?.total??0,withActual:advisory?.news?.withActual??0}},
    note:"Research and paper trading only. Strategies here are research evidence, not trade instructions."};
}

// The page script is a real function so it can be tested; it is serialised into the page.
function pageMain(){
  const $=id=>document.getElementById(id);
  function el(tag,text,cls){const e=document.createElement(tag);if(text!==undefined&&text!==null)e.textContent=String(text);if(cls)e.className=cls;return e;}
  const clean=s=>String(s??"—").replace(/_/g," ");
  const when=e=>e?new Date(e*1000).toLocaleString("en-PH",{timeZone:"Asia/Manila",weekday:"short",month:"short",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false}):"—";
  const ago=s=>s<90?Math.round(s)+"s ago":s<5400?Math.round(s/60)+" min ago":Math.round(s/3600)+" h ago";
  const STATUS={CANDIDATE:["Candidate","cand"],NO_EDGE:["Tested: no edge","none"],WATCH:["To watch","watch"]};
  const MKT={STEP_INDEX:"Step Index",XAUUSD:"XAUUSD (gold)",US30:"US30",BTCUSD:"BTCUSD (Bitcoin)"};
  let DATA=null,cur="US30";
  function badge(st){const b=STATUS[st]||[st,"watch"];return el("span",b[0],"badge "+b[1]);}
  function row(k,v){const r=el("div",undefined,"row");r.append(el("span",k,"muted"),el("strong",v));return r;}
  function copy(text,btn){const done=()=>{btn.textContent="Copied";setTimeout(()=>{btn.textContent=btn.dataset.label},1500)};
    try{navigator.clipboard.writeText(text).then(done,()=>{btn.textContent="Select the text and copy"})}catch(e){btn.textContent="Select the text and copy"}}
  function matrix(){
    const s=el("section",undefined,"panel");s.append(el("h2","Has Quorum researched a strategy for this pair?"));
    const t=el("table"),hd=el("tr");["Pair","Strategies researched","Result","Ready to test on a demo?",""].forEach(h=>hd.append(el("th",h)));t.append(hd);
    DATA.markets.forEach(m=>{const r=el("tr");
      const res=m.candidates?m.candidates+" candidate"+(m.candidates>1?"s":"")+(m.watch?", "+m.watch+" to watch":"")+", "+m.noEdge+" with no edge":m.watch?"No proven edge. "+m.watch+" idea"+(m.watch>1?"s":"")+" to watch, "+m.noEdge+" with no edge":m.researched?"None found: all "+m.noEdge+" tested show no edge":"Nothing researched yet";
      const strategies=DATA.strategies.filter(x=>x.market===m.symbol),ready=strategies.filter(x=>x.pine&&x.status==="CANDIDATE").length;
      const demo=ready?"Yes: script and steps on the card":strategies.some(x=>x.status==="WATCH")?"Manual forward test only: steps on the card":strategies.some(x=>x.pine)?"Only for curiosity (no edge)":"Nothing to run: no rule worth testing";
      const go=el("button","Open "+m.label,"link");go.addEventListener("click",()=>show(m.symbol));
      const td=el("td");td.append(go);
      [m.label,String(m.researched),res,demo].forEach(v=>r.append(el("td",v)));r.append(td);t.append(r)});
    s.append(t);return s;}
  function marketCards(){
    const w=el("div",undefined,"cards");
    DATA.markets.forEach(m=>{const c=el("article",undefined,"card"+(cur===m.symbol?" sel":""));
      c.append(el("div",m.label,"eyebrow"),el("div",m.price==null?"—":m.price.toLocaleString("en-US",{maximumFractionDigits:3}),"value"));
      const l=m.live;
      c.append(el("div",l?clean(l.regime)+" volatility · "+(l.range_ratio_24h==null?"—":l.range_ratio_24h+"x normal")+" · 24h "+(l.change_24h_pct==null?"—":l.change_24h_pct+"%"):"Live conditions not computed yet","muted"));
      c.append(el("div",(m.fresh?"Data live":"Data stale")+" · "+m.bars+" bars stored"+(m.last_epoch?" · last "+when(m.last_epoch):""),m.fresh?"good":"warn"));
      const b=el("button",m.candidates?m.candidates+" candidate strategy":m.watch?m.watch+" idea"+(m.watch>1?"s":"")+" to watch":"No strategy with an edge","link");b.addEventListener("click",()=>show(m.symbol));c.append(b);w.append(c)});
    return w;}
  function strategyCard(s){
    const d=el("details",undefined,"strat"),sm=el("summary");
    sm.append(badge(s.status),el("strong"," "+s.name));d.append(sm);
    d.append(el("p",s.verdict));
    const r=s.rules;d.append(el("h3","Rules in plain words"));
    [["Enter",r.entry],["Stop",r.stop],["Exit",r.exit],["Size",r.size],["Clock",r.clock]].forEach(([k,v])=>d.append(row(k,v)));
    const plain=["Strategy: "+MKT[s.market]+" · "+s.name,"Enter: "+r.entry,"Stop: "+r.stop,"Exit: "+r.exit,"Size: "+r.size,"Clock: "+r.clock].join("\n");
    const bar=el("div",undefined,"actions"),cb=el("button","Copy the rules");cb.dataset.label="Copy the rules";cb.addEventListener("click",()=>copy(plain,cb));bar.append(cb);
    if(s.pine){const a=el("a","Download TradingView script");a.setAttribute("href",s.pine);a.setAttribute("download","");bar.append(a);
      const pb=el("button","Copy the script");pb.dataset.label="Copy the script";pb.addEventListener("click",async()=>{try{const x=await fetch(s.pine);copy(await x.text(),pb)}catch(e){pb.textContent="Download it instead"}});bar.append(pb);}
    d.append(bar);
    if(s.pine)d.append(el("p","The script was written from the rule definition and has not been compiled by Quorum. Paste it into TradingView's Pine Editor; if it shows an error, tell Quorum and it will be fixed.","muted"));
    d.append(el("h3","How to test it on a demo account"));const ol=el("ol");s.demo.forEach(x=>ol.append(el("li",x)));d.append(ol);
    d.append(el("h3","What Quorum is seeing now"));
    if(s.live){const st=s.live.state;d.append(row("Live state",st?clean(st.status)+" · "+st.bars+" bars · checked "+when(st.last_epoch):"Not evaluated yet"),row("Last signal",s.live.lastSignal?when(s.live.lastSignal.epoch)+" · entry "+s.live.lastSignal.entry+" · stop "+s.live.lastSignal.stop:"None recorded"));
      if(s.id==="us30_weekly_dip")d.append(row("Next entry window opens",when(DATA.next.mondayDipEntry)+" (Manila)"));}
    else d.append(el("p","This idea is research only; Quorum does not run it live.","muted"));
    d.append(el("h3","Evidence"));
    s.evidence.forEach(e=>{const p=el("div",undefined,"ev");p.append(el("strong",e.title+" · "+clean(e.verdict)),el("div",e.summary,"muted"));d.append(p)});
    d.append(el("h3","Caveats"));const ul=el("ul");s.caveats.forEach(x=>ul.append(el("li",x)));d.append(ul);
    return d;}
  function show(sym){
    cur=sym;const tabs=$("tabs");tabs.replaceChildren();
    DATA.markets.forEach(m=>{const b=el("button",m.label);b.setAttribute("aria-current",String(m.symbol===sym));b.addEventListener("click",()=>show(m.symbol));tabs.append(b)});
    const m=DATA.markets.find(x=>x.symbol===sym),v=$("view");v.replaceChildren();
    const ban=el("div",undefined,"banner "+(m.candidates||m.watch?"cand":"none"));ban.append(el("strong",m.label+" · "+(m.candidates?"one researched candidate":m.watch?"no proven edge, "+(m.watch>1?m.watch+" ideas":"one idea")+" to watch":"no strategy with an edge found")),el("div",m.headline||""));v.append(ban);
    const p=el("section",undefined,"panel");p.append(el("h2","Strategies Quorum has researched for "+m.label),el("p","Open a strategy to see its rules, how to test it on a demo account, and what Quorum is seeing now.","muted"));
    const list=DATA.strategies.filter(x=>x.market===sym);
    if(!list.length)p.append(el("p","Nothing researched yet.","muted"));
    list.sort((a,b)=>(a.status==="CANDIDATE"?0:1)-(b.status==="CANDIDATE"?0:1)).forEach((s,i)=>{const c=strategyCard(s);if(i===0&&s.status==="CANDIDATE")c.setAttribute("open","");p.append(c)});
    v.append(p);
    const l=m.live,lp=el("section",undefined,"panel");lp.append(el("h2","Live conditions"));
    if(l){[["Volatility",clean(l.regime)+" · last 24h range is "+(l.range_ratio_24h==null?"—":l.range_ratio_24h+"x")+" its "+l.reference],["24h change",(l.change_24h_pct==null?"—":l.change_24h_pct+"%")],["Bars stored in 24h",l.stored_bars_24h+" of "+l.expected_bars_24h]].forEach(([k,x])=>lp.append(row(k,x)))}
    else lp.append(el("p","Not computed yet. This refreshes hourly.","muted"));
    v.append(lp);
    const ev=DATA.next.upcoming;
    if(sym!=="STEP_INDEX"){const np=el("section",undefined,"panel");np.append(el("h2","Next high-impact USD releases"),el("p",DATA.next.news.total+" events stored, "+DATA.next.news.withActual+" with an official actual.","muted"));
      if(!ev.length)np.append(el("p","None stored.","muted"));else{const t=el("table"),hd=el("tr");["Release (Manila)","Event","Consensus","Previous","Actual"].forEach(h=>hd.append(el("th",h)));t.append(hd);ev.forEach(e=>{const r=el("tr");[when(e.release_at),e.title,e.forecast_text||"—",e.previous_text||"—",e.actual_text||"—"].forEach(x=>r.append(el("td",x)));t.append(r)});np.append(t)}
      v.append(np);}
    if(location.hash!=="#"+sym)try{history.replaceState(null,"","#"+sym)}catch(e){}}
  function health(){
    const h=DATA.health,s=el("section",undefined,"panel");s.append(el("h2","System health"),el("p",h.workersOnline+" workers active · "+h.workersIdle+" idle · "+h.workersRetired+" retired (old Deriv gold and US30 streams, no longer collected) · "+h.warnings24h+" warnings in 24 hours.","muted"));
    DATA.workers.filter(w=>w.group!=="retired").forEach(w=>s.append(row(w.id.replace(/_/g," "),clean(w.status)+" · "+ago(w.age)+(w.group==="idle"?" · idle":""))));return s;}
  async function load(){
    try{const r=await fetch("/api/home");if(!r.ok)throw new Error("HTTP "+r.status);DATA=await r.json();}
    catch(e){$("error").textContent="Could not load the dashboard: "+(e&&e.message||"error");$("error").hidden=false;return;}
    $("error").textContent="";$("error").hidden=true;
    $("sub").textContent="Updated "+when(DATA.asOf)+" Manila · "+DATA.note;
    const top=$("top");top.replaceChildren(marketCards(),matrix());
    const h=location.hash.replace("#","");show(DATA.markets.some(m=>m.symbol===h)?h:cur);
    $("foot").replaceChildren(health());}
  // Polite polling: nothing is requested while the tab is hidden, requests never overlap, and a failed load backs off (2 min, 4 min, 8 min, capped).
  let busy=false,lastAt=0,fails=0;
  async function poll(force){
    if(busy||(!force&&document.hidden))return;
    if(!force&&Date.now()-lastAt<120000*Math.min(4,Math.pow(2,fails)))return;
    busy=true;lastAt=Date.now();
    try{await load();fails=$("error").hidden?0:Math.min(fails+1,2);}finally{busy=false;}
  }
  $("refresh").addEventListener("click",()=>poll(true));poll(true);
  setInterval(()=>poll(false),30000);
  document.addEventListener("visibilitychange",()=>{if(!document.hidden)poll(false);});
}

const CSS=":root{color-scheme:dark;--bg:#0b1220;--panel:#131f31;--border:#283a52;--muted:#a8b9cf;--teal:#55dfc4;--gold:#f4c77b;--red:#ff8d93}*{box-sizing:border-box}body{margin:0;color:#edf4ff;background:var(--bg);font:15px/1.5 system-ui,sans-serif}main{max-width:1180px;margin:0 auto;padding:22px}header{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:flex-start}h1{font-size:28px;margin:2px 0}h2{font-size:18px;margin:0 0 10px}h3{font-size:14px;margin:16px 0 6px;color:var(--teal)}.eyebrow{color:var(--teal);font-size:11px;letter-spacing:.13em;text-transform:uppercase}.muted{color:var(--muted)}.good{color:var(--teal)}.warn{color:var(--gold)}a,button.link{color:var(--teal)}button,a.btn{font:inherit;color:inherit;background:#182a40;border:1px solid var(--border);border-radius:8px;padding:8px 12px;cursor:pointer}button:hover{border-color:var(--teal)}button:focus-visible,a:focus-visible,summary:focus-visible{outline:2px solid var(--teal)}button.link{background:none;border:0;padding:4px 0;text-decoration:underline}.chip{font-size:12px;color:var(--teal);border:1px solid #36535b;border-radius:30px;padding:6px 12px}.cards{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:16px 0}.card,.panel{background:var(--panel);border:1px solid var(--border);border-radius:14px;padding:16px;margin-bottom:14px;min-width:0}.card{margin:0}.card.sel{border-color:var(--teal)}.value{font-size:26px;font-weight:750;font-variant-numeric:tabular-nums}table{border-collapse:collapse;width:100%;font-size:14px;text-align:left}th,td{border-bottom:1px solid var(--border);padding:9px 8px;vertical-align:top}th{color:var(--muted);font-size:12px}#tabs{display:flex;gap:8px;flex-wrap:wrap;margin:6px 0 12px}#tabs button[aria-current=true]{border-color:var(--teal);color:var(--teal)}.banner{border:1px solid var(--border);border-radius:12px;padding:12px 14px;margin-bottom:14px}.banner.cand{border-color:#36535b;background:#12302f}.banner.none{background:#241f12;border-color:#4b4126}.badge{font-size:12px;border-radius:20px;padding:3px 10px;border:1px solid var(--border);margin-right:6px}.badge.cand{color:var(--teal);border-color:var(--teal)}.badge.watch{color:#9ec5ff;border-color:#40608f}.badge.none{color:var(--gold);border-color:#6a5a30}.strat{border:1px solid var(--border);border-radius:10px;padding:10px 14px;margin:10px 0;background:#0f1a2b}summary{cursor:pointer;padding:4px 0}.row{display:flex;justify-content:space-between;gap:14px;border-bottom:1px solid var(--border);padding:8px 0}.row strong{text-align:right;overflow-wrap:anywhere}.actions{display:flex;gap:10px;flex-wrap:wrap;margin:12px 0}.actions a{color:var(--teal);border:1px solid var(--border);border-radius:8px;padding:8px 12px;text-decoration:none}.ev{border-left:3px solid var(--border);padding:4px 10px;margin:8px 0}.notice{padding:12px;border:1px solid #6a5a30;background:#24291e;border-radius:10px;color:#f2d69c}@media(max-width:800px){.cards{grid-template-columns:1fr}.row{flex-direction:column;gap:2px}.row strong{text-align:left}main{padding:14px}}";

export const HOME_PAGE='<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Quorum AI | Dashboard</title><style>'+CSS+'</style></head><body><main>'
+'<header><div><div class="eyebrow">Quorum AI · research only</div><h1>What Quorum knows</h1><div class="muted" id="sub">Loading…</div></div>'
+'<div><span class="chip">REAL ORDERS DISABLED</span> <button id="refresh">Refresh</button> <a href="/advisory">Market advisory</a> · <a href="/dashboard/classic">Detailed dashboard</a></div></header>'
+'<div id="error" role="alert" class="notice" hidden></div><div id="top"></div>'
+'<nav id="tabs" aria-label="Markets"></nav><div id="view"></div><div id="foot"></div>'
+'<p class="muted">Research and paper trading only. A strategy marked candidate is worth testing on a demo account; it is not a trade instruction and not a promise of profit.</p></main>'
+'<script>('+pageMain.toString()+')()</script></body></html>';
