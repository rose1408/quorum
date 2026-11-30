// Quorum cloud V5: bounded research, frozen forward trials, private dashboard.
const PAIRS = Object.freeze({
  BTCUSD: "BTC/USD", ETHUSD: "ETH/USD",
  LTCUSD: "LTC/USD", XRPUSD: "XRP/USD"
});
const DERIV = Object.freeze({STEP_INDEX:"stpRNG", US30:"OTC_DJI", XAUUSD:"frxXAUUSD"});
const TF = 300; // retained for inactive Kraken M5 parser
export const FOCUS = Object.freeze({
  STEP_INDEX:Object.freeze([300]), US30:Object.freeze([300]), XAUUSD:Object.freeze([300,900])
});
export function allowedFocus(symbol,tf){return FOCUS[symbol]?.includes(tf)===true;}
const LIMIT = 48;
const DERIV_LIMIT = 96;

export function parseKraken(payload, pair, now, last = null) {
  if (!Array.isArray(payload?.error) || payload.error.length ||
      !Array.isArray(payload?.result?.[pair])) {
    throw new Error("PROVIDER_RESPONSE_INVALID");
  }
  const rows = payload.result[pair];
  if (rows.length < 1 || rows.length > 720) throw new Error("PROVIDER_ROW_COUNT");
  const closed = [];
  let previous = 0;
  // Kraken's last returned candle is always uncommitted.
  for (const r of rows.slice(0, -1)) {
    if (!Array.isArray(r) || r.length !== 8 ||
        [0,1,2,3,4,6].some(i => r[i] === null || r[i] === "" ||
          !["string","number"].includes(typeof r[i]))) throw new Error("INVALID_CANDLE");
    const [t,o,h,l,c,v] = [0,1,2,3,4,6].map(i => Number(r[i]));
    if (!Number.isSafeInteger(t) || t <= previous || t <= 0 || t % TF ||
        ![o,h,l,c,v].every(Number.isFinite) || l <= 0 || v < 0 ||
        h < Math.max(o,c) || l > Math.min(o,c) || h < l)
      throw new Error("INVALID_CANDLE");
    previous = t;
    if (t + TF <= now && (last === null || t > last)) closed.push([t,o,h,l,c,v]);
  }
  if (last !== null && closed.length && closed[0][0] !== last + TF)
    throw new Error("HISTORY_GAP");
  const selected = last === null ? closed.slice(-LIMIT) : closed.slice(0,LIMIT);
  for (let i=1;i<selected.length;i++) {
    if (selected[i][0] !== selected[i-1][0] + TF) throw new Error("HISTORY_GAP");
  }
  return selected;
}

// Public Deriv Options history only; no authentication or trading operations.
export async function derivRequest(symbol,tf,Socket=globalThis.WebSocket,timeoutMs=12000) {
  return await new Promise((resolve,reject)=>{
    let ws,done=false,opened=false,timer;
    function finish(error,value) {
      if(done)return;
      done=true;clearTimeout(timer);
      try{ws?.close(1000,"complete");}catch{}
      if(error)reject(error);else resolve(value);
    }
    try{
      ws=new Socket("wss://api.derivws.com/trading/v1/options/ws/public");
      timer=setTimeout(()=>finish(new Error(opened?"DERIV_RESPONSE_TIMEOUT":"DERIV_CONNECT_TIMEOUT")),timeoutMs);
      ws.addEventListener("open",()=>{
        opened=true;
        try{ws.send(JSON.stringify({ticks_history:symbol,style:"candles",end:"latest",
          granularity:tf,count:DERIV_LIMIT+2,req_id:1}));}
        catch{finish(new Error("DERIV_SEND_FAILED"));}
      });
      ws.addEventListener("message",event=>{
        if(typeof event.data!=="string" || event.data.length>200000){
          finish(new Error("DERIV_FRAME_INVALID"));return;
        }
        let payload;
        try{payload=JSON.parse(event.data);}catch{finish(new Error("DERIV_JSON_INVALID"));return;}
        if(payload?.error){
          const code=payload.error.code;
          finish(new Error(typeof code==="string" && /^[A-Za-z0-9_]{1,48}$/.test(code)?"DERIV_API_"+code:"DERIV_API_ERROR"));
          return;
        }
        finish(null,payload);
      });
      ws.addEventListener("error",()=>finish(new Error(opened?"DERIV_SOCKET_ERROR":"DERIV_CONNECT_ERROR")));
      ws.addEventListener("close",()=>finish(new Error(opened?"DERIV_SOCKET_CLOSED":"DERIV_CONNECT_CLOSED")));
    }catch{finish(new Error("DERIV_SOCKET_INIT_FAILED"));}
  });
}

export function parseDeriv(payload,symbol,now,last=null,continuous=false,tf=300) {
  if(tf!==300&&tf!==900)throw new Error("TIMEFRAME_INVALID");
  if(payload?.error || payload?.msg_type!=="candles" || payload.req_id!==1 ||
      payload.echo_req?.ticks_history!==symbol || Number(payload.echo_req?.granularity)!==tf ||
      !Array.isArray(payload.candles) || !payload.candles.length || payload.candles.length>DERIV_LIMIT+2)
    throw new Error("PROVIDER_RESPONSE_INVALID");
  let previous=0, excludedLeadingEpoch=null;
  const rows=[];
  for(const [index,r] of payload.candles.entries()){
    const raw=[r?.epoch,r?.open,r?.high,r?.low,r?.close];
    if(raw.some(v=>v===null||v===""||!["string","number"].includes(typeof v)))
      throw new Error("INVALID_CANDLE");
    const [t,o,h,l,c]=raw.map(Number);
    if(!Number.isSafeInteger(t)||t<=previous||t<=0||
        ![o,h,l,c].every(Number.isFinite)||l<=0||h<Math.max(o,c)||l>Math.min(o,c)||h<l)
      throw new Error("INVALID_CANDLE");
    previous=t;
    if(t%tf){
      // Live probe 46383719347: a session-market history response can begin
      // with an off-grid fragment. Never round it or use it in research.
      // Only the first row may be omitted, and only for noncontinuous markets.
      if(index!==0||continuous||payload.candles.length<2)
        throw new Error("INVALID_CANDLE");
      excludedLeadingEpoch=t;
      continue;
    }
    if(t+tf<=now&&(last===null||t>last))rows.push([t,o,h,l,c,null]);
  }
  const selected=last===null?rows.slice(-DERIV_LIMIT):rows.slice(0,DERIV_LIMIT);
  let prior=last,gap=false;
  for(const row of selected){
    if(prior!==null&&row[0]!==prior+tf)gap=true;
    prior=row[0];
  }
  if(gap&&continuous)throw new Error("HISTORY_GAP");
  // Session-market gaps are flagged, not assumed to be legitimate exchange closures.
  return excludedLeadingEpoch===null?{candles:selected,gap}:{candles:selected,gap,excludedLeadingEpoch};
}

async function collectOne(env) {
  const db = env.RESEARCH_DB;
  const now = Math.floor(Date.now()/1000);
  const market = await db.prepare(`
    SELECT m.symbol, m.provider, m.provider_symbol, m.timeframe_seconds, c.last_candle_epoch
    FROM quorum_markets m LEFT JOIN quorum_collectors c
      ON c.symbol=m.symbol AND c.provider=m.provider
      AND c.timeframe_seconds=m.timeframe_seconds
    WHERE m.enabled=1 AND m.provider='DERIV_PUBLIC'
      AND ((m.symbol IN ('STEP_INDEX','US30') AND m.timeframe_seconds=300)
        OR (m.symbol='XAUUSD' AND m.timeframe_seconds IN (300,900)))
    ORDER BY COALESCE(c.last_attempt_at,0),m.symbol,m.timeframe_seconds LIMIT 1
  `).first();
  if (!market) return "NO_ENABLED_STREAMS";
  const symbol=market.symbol, pair=DERIV[symbol];
  const tf=market.timeframe_seconds;
  const key=[symbol,market.provider,tf];
  await db.prepare(`
    INSERT INTO quorum_collectors
      (symbol,provider,timeframe_seconds,last_attempt_at,status)
    VALUES (?,?,?,?,'COLLECTING')
    ON CONFLICT(symbol,provider,timeframe_seconds)
    DO UPDATE SET last_attempt_at=excluded.last_attempt_at,status='COLLECTING'
  `).bind(...key,now).run();
  let stage="MAPPING";
  try {
    if (!pair || pair!==market.provider_symbol || !allowedFocus(symbol,tf)) throw new Error("MARKET_MAPPING_INVALID");
    const last=market.last_candle_epoch ?? null;
    stage="DERIV_REQUEST";
    const payload=await derivRequest(pair,tf);
    stage="CANDLE_VALIDATION";
    const {candles,gap,excludedLeadingEpoch}=parseDeriv(payload,pair,now,last,symbol==="STEP_INDEX",tf);
    if (!candles.length && last===null) throw new Error("NO_CLOSED_CANDLES");
    const latest=candles.at(-1)?.[0] ?? last;
    stage="D1_PREPARE";
    const statements=[];
    // 8 rows * 9 bound values = 72, below D1's 100-parameter statement limit.
    for (let i=0;i<candles.length;i+=8) {
      const chunk=candles.slice(i,i+8);
      statements.push(db.prepare(`
        INSERT OR IGNORE INTO quorum_candles
        (symbol,provider,timeframe_seconds,epoch,open,high,low,close,volume)
        VALUES ${chunk.map(()=>"(?,?,?,?,?,?,?,?,?)").join(",")}
      `).bind(...chunk.flatMap(row=>[...key,...row])));
    }
    const status=gap?"SESSION_GAP_UNVERIFIED":
      now-(latest+tf)>Math.max(900,3*tf)?"STALE_OR_MARKET_CLOSED_UNVERIFIED":"ONLINE";
    if(excludedLeadingEpoch!==undefined && (last===null||excludedLeadingEpoch>last)) statements.push(db.prepare(`
      INSERT INTO quorum_system_events(event_type,component,severity,message)
      VALUES ('LEADING_FRAGMENT_EXCLUDED',?,'INFO',?)
    `).bind(symbol+":"+tf,"Off-grid first history candle excluded; epoch="+excludedLeadingEpoch));
    if(gap) statements.push(db.prepare(`
      INSERT INTO quorum_system_events(event_type,component,severity,message)
      VALUES ('CANDLE_GAP',?,'WARNING','Session-market gap requires calendar validation')
    `).bind(symbol+":"+tf));
    statements.push(db.prepare(`
      UPDATE quorum_collectors
      SET last_candle_epoch=MAX(COALESCE(last_candle_epoch,0),?),
          last_success_at=?,status=?,failure_count=0
      WHERE symbol=? AND provider=? AND timeframe_seconds=?
    `).bind(latest,now,status,...key));
    stage="D1_BATCH";
    await db.batch(statements);
    return {status,key};
  } catch (error) {
    const known=["PROVIDER_RESPONSE_INVALID","PROVIDER_ROW_COUNT","INVALID_CANDLE",
      "HISTORY_GAP","MARKET_MAPPING_INVALID","PROVIDER_HTTP_ERROR","NO_CLOSED_CANDLES",
      "DERIV_UPGRADE_FAILED","DERIV_TIMEOUT","DERIV_SOCKET_ERROR","DERIV_SOCKET_CLOSED"];
    const detail=String(error?.message??"");
    const status=known.includes(detail)||/^DERIV_[A-Za-z0-9_]{1,64}$/.test(detail)
      ?detail:stage+"_FAILED";
    // Do not persist arbitrary exception text or provider payloads. Preserve safe error class and stage.
    const errorType=typeof error?.name==="string"&&/^[A-Za-z0-9_]{1,40}$/.test(error.name)?error.name:"Error";
    await db.prepare(`
      UPDATE quorum_collectors SET status=?,failure_count=failure_count+1
      WHERE symbol=? AND provider=? AND timeframe_seconds=?
    `).bind(status,...key).run();
    console.warn("Quorum collector blocked",symbol,tf,status,stage,errorType);
    try {
      await db.prepare(`INSERT INTO quorum_system_events(event_type,component,severity,message)
        VALUES ('COLLECTION_ERROR',?,'WARNING',?)`)
        .bind(symbol+":"+tf,stage+" | "+status+" | "+errorType).run();
    }catch{console.warn("Quorum diagnostic event write failed",symbol,tf);}
    return {status,key};
  }
}

export default {
  async fetch(request, env, ctx) {
    const path = new URL(request.url).pathname;
    if (request.method!=="GET") return new Response("Method not allowed",{status:405});
    if (path==="/api/research") {
      if (!await authorizeOwnerRequest(request,env,ctx)) return Response.json({error:"OWNER_AUTH_REQUIRED"},{status:403,headers:{"Cache-Control":"no-store"}});
      try { return Response.json(await dashboardData(env.RESEARCH_DB,new URL(request.url)),{headers:{"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}}); }
      catch {return Response.json({error:"RESEARCH_SCHEMA_OR_QUERY_UNAVAILABLE"},{status:503,headers:{"Cache-Control":"no-store"}});}
    }
    if (path==="/dashboard") return new Response(DASHBOARD,{headers:{
      "Content-Type":"text/html; charset=utf-8",
      "Cache-Control":"no-store",
      "X-Content-Type-Options":"nosniff",
      "Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    }});
    if (path!=="/" && path!=="/api/health") return new Response("Not found",{status:404});
    const headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"};
    try {
      const r=await env.RESEARCH_DB.prepare("SELECT 1 AS connected").first();
      if (r?.connected!==1) throw new Error("DB");
      return Response.json({application:"Quorum AI",environment:"CLOUD",worker_status:"ONLINE",
        database_status:"CONNECTED",collector:"DERIV_FOCUS_M5_M15_HANDLER_INSTALLED",
        version:"cloud-focus-v5.5",focus:FOCUS,dashboard:"/dashboard",
        research_engine:"INSTALLED_NOT_ACCEPTED",continuous_learning:"PROSPECTIVE_EVIDENCE_REQUIRED",trading_enabled:false},{headers});
    } catch {
      return Response.json({application:"Quorum AI",database_status:"CONNECTION_FAILED",
        trading_enabled:false},{status:503,headers});
    }
  },
  async scheduled(controller,env) {
    const db=env.RESEARCH_DB;
    const started=Math.floor(Date.now()/1000);
    await db.prepare(`INSERT INTO quorum_workers(worker_id,worker_type,status,heartbeat_at)
      VALUES ('cloud-market-collector','MARKET_COLLECTOR','RUNNING',?)
      ON CONFLICT(worker_id) DO UPDATE SET status='RUNNING',heartbeat_at=excluded.heartbeat_at`).bind(started).run();
    try {
      const result=await collectOne(env);
      const status=typeof result==="string"?result:result.status;
      await db.prepare("UPDATE quorum_workers SET status=?,heartbeat_at=? WHERE worker_id='cloud-market-collector'")
        .bind(status,Math.floor(Date.now()/1000)).run();
      if(status==="ONLINE" && result.key) {
        const workerId="research:"+result.key.join(":");
        let researchStatus="RESEARCH_FAILED";
        try { researchStatus=await researchCycle(db,result.key,Math.floor(Date.now()/1000)); }
        catch { console.warn("Quorum research deferred: schema, resource or research error"); }
        await db.prepare(`INSERT INTO quorum_workers(worker_id,worker_type,status,heartbeat_at)
          VALUES (?,'RESEARCH',?,?) ON CONFLICT(worker_id) DO UPDATE SET status=excluded.status,heartbeat_at=excluded.heartbeat_at`)
          .bind(workerId,researchStatus,Math.floor(Date.now()/1000)).run();
      }
    } catch(error) {
      await db.prepare("UPDATE quorum_workers SET status='SCHEDULER_FAILED',heartbeat_at=? WHERE worker_id='cloud-market-collector'")
        .bind(Math.floor(Date.now()/1000)).run();
      throw error;
    }
  }
};


const POLICY="bounded-v1";
const FAMILIES=["trend","breakout","reversion"];
const COST_ATR=0.10; // hypothetical round-trip cost, NOT broker verified
const TRAIN=24,HOLDOUT=16,FORWARD=24,WARM=21;
function avg(v){return v.reduce((a,b)=>a+b,0)/v.length;}
function atrAt(rows,i){let total=0;for(let j=i-13;j<=i;j++){const b=rows[j],p=rows[j-1];total+=Math.max(b.high-b.low,Math.abs(b.high-p.close),Math.abs(b.low-p.close));}return total/14;}
export function validWindow(rows,tf){
  return rows.length>0&&rows.every((r,i)=>Number.isSafeInteger(r.epoch)&&r.epoch%tf===0&&
    [r.open,r.high,r.low,r.close].every(Number.isFinite)&&r.low>0&&
    r.high>=Math.max(r.open,r.close)&&r.low<=Math.min(r.open,r.close)&&
    (!i||r.epoch===rows[i-1].epoch+tf));
}
export function signalAt(rows,i,family){
  if(i<20)return null;
  const recent=rows.slice(i-20,i+1),b=rows[i],atr=atrAt(rows,i);
  if(!Number.isFinite(atr)||atr<=0)return null;
  const fast=avg(recent.slice(-8).map(r=>r.close)),slow=avg(recent.map(r=>r.close));
  const prior=recent.slice(0,-1),hi=Math.max(...prior.map(r=>r.high)),lo=Math.min(...prior.map(r=>r.low));
  let side=0;
  if(family==="trend")side=fast>slow&&b.close>fast?1:fast<slow&&b.close<fast?-1:0;
  if(family==="breakout")side=b.close>hi?1:b.close<lo?-1:0;
  if(family==="reversion")side=b.close<slow-atr?1:b.close>slow+atr?-1:0;
  return side?{side,atr}:null;
}
// Frozen signal at prior closed candle; fill at next open; close within that bar.
// Conservative stop-first ordering if stop and target both touched. No overnight positions.
// Independent normalized accounts, not broker lots. Stop/target use previous ATR.
export function simulateWindow(rows,start,end,family){
  let equity=100,peak=100,drawdown=0,day=null,dayEquity=100,blocked=false,halt=false,streak=0;
  const trades=[];
  for(let i=start;i<end;i++){
    const b=rows[i],d=Math.floor(b.epoch/86400);
    if(d!==day){day=d;dayEquity=equity;blocked=false;}
    if(halt||blocked)continue;
    const p=signalAt(rows,i-1,family);if(!p)continue;
    const risk=p.atr,cost=COST_ATR*risk,stop=b.open-p.side*risk,target=b.open+p.side*1.5*risk;
    if(stop<=0||target<=0)continue;
    const stopHit=p.side===1?b.low<=stop:b.high>=stop;
    const targetHit=p.side===1?b.high>=target:b.low<=target;
    const exit=stopHit?stop:targetHit?target:b.close;
    const size=Math.min(.01*equity/(risk+cost),Math.max(0,equity-.97*dayEquity)/(risk+cost),equity/b.open);
    if(size<=0)continue;
    // Conservative adverse excursion before exit; not a tick-path reconstruction.
    const adverse=p.side===1?Math.max(stop,b.low):Math.min(stop,b.high);
    const marked=equity+size*(p.side*(adverse-b.open)-cost);
    const netR=(p.side*(exit-b.open)-cost)/risk,pnl=size*netR*risk;
    equity+=pnl;peak=Math.max(peak,equity);
    drawdown=Math.max(drawdown,1-Math.min(equity,marked)/peak);
    streak=pnl<0?streak+1:0;
    if(Math.min(marked,equity)<=.97*dayEquity)blocked=true;
    if(drawdown>=.10||streak>=4||equity<=0)halt=true;
    trades.push({epoch:b.epoch,side:p.side,entry:b.open,exit,netR,pnl,equity,reason:stopHit?"STOP":targetHit?"TARGET":"BAR_CLOSE"});
  }
  return {family,closed:trades.length,netR:trades.reduce((n,t)=>n+t.netR,0),returnPct:equity-100,equity,drawdown,halt,trades};
}
function metrics(r){const {trades,...m}=r;return m;}
export function chooseCandidate(rows,observations=[],cycle=0){
  // Selection uses training bars only. Holdout cannot influence family selection.
  const start=rows.length-TRAIN-HOLDOUT,end=rows.length-HOLDOUT;
  if(start<WARM)return null;
  let families=FAMILIES;
  const prior=FAMILIES.map(f=>({f,score:observations.filter(x=>x.family===f).reduce((n,x)=>n+Math.max(-1,Math.min(1,x.score)),0)/(3+observations.filter(x=>x.family===f).length)}));
  if(observations.length>=3){prior.sort((a,b)=>b.score-a.score||a.f.localeCompare(b.f));families=[prior[0].f,prior[1+cycle%2].f];}
  const rank=FAMILIES.map(f=>simulateWindow(rows,start,end,f)).filter(r=>r.closed>=3&&!r.halt).sort((a,b)=>b.netR-a.netR||a.family.localeCompare(b.family));
  const adaptive=rank.find(r=>families.includes(r.family)),control=rank[0];
  const arm=r=>r?{family:r.family,training:metrics(r),holdout:metrics(simulateWindow(rows,end,rows.length,r.family))}:null;
  return {adaptive:arm(adaptive),control:arm(control),families,trainStart:rows[start].epoch,holdoutStart:rows[end].epoch};
}
function passes(arm){return !!arm&&arm.training.netR>0&&arm.holdout.closed>=3&&arm.holdout.netR>0&&!arm.holdout.halt;}
export async function researchCycle(db,key,now){
  const [symbol,provider,tf]=key;
  const q=await db.prepare(`SELECT epoch,open,high,low,close FROM quorum_candles
    WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch<=?
    ORDER BY epoch DESC LIMIT 120`).bind(...key,now-tf).all();
  const all=q.results.reverse();
  if(!all.length)return "NO_DATA";
  const cutoff=all.at(-1).epoch;
  // Only contiguous suffixes enter research; session boundaries are not silently bridged.
  let k=all.length-1;while(k>0&&all[k].epoch-all[k-1].epoch===tf)k--;
  const rows=all.slice(k);
  const pending=await db.prepare(`SELECT * FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=?
      AND policy=? AND state='FROZEN' ORDER BY cutoff LIMIT 1`).bind(...key,POLICY).first();
  if(pending){
    const eligible=all.filter(r=>r.epoch>=pending.forward_start);
    if(eligible.length<FORWARD)return "AWAITING_FORWARD_BARS";
    const window=eligible.slice(0,FORWARD);
    const i=all.findIndex(r=>r.epoch===window[0].epoch);
    if(i<WARM||window[0].epoch!==pending.forward_start||!validWindow(all.slice(i-WARM,i+FORWARD),tf)){
      await db.prepare("UPDATE quorum_cloud_trials SET state='GAP_REJECTED',completed_at=? WHERE id=? AND state='FROZEN'").bind(now,pending.id).run();return "GAP_REJECTED";
    }
    const plan=JSON.parse(pending.plan_json);
    const a=passes(plan.adaptive)?simulateWindow(all,i,i+FORWARD,plan.adaptive.family):null;
    const b=passes(plan.control)?simulateWindow(all,i,i+FORWARD,plan.control.family):null;
    const enough=a&&b&&a.closed>=5&&b.closed>=5;
    const outcome=!enough?"INSUFFICIENT_EVIDENCE":a.netR>b.netR&&a.drawdown<=b.drawdown&&!a.halt?"ADAPTIVE_BETTER_WINDOW":"NO_ADAPTIVE_EDGE";
    const result={prospective:true,first:window[0].epoch,last:window.at(-1).epoch,adaptive:a?metrics(a):null,control:b?metrics(b):null,outcome,costModel:"HYPOTHETICAL_ATR_10_PERCENT",notBrokerCertified:true};
    const writes=[];
    for(const [arm,run] of [["adaptive",a],["control",b]])if(run){
      for(let j=0;j<run.trades.length;j+=8){const group=run.trades.slice(j,j+8);writes.push(db.prepare(`INSERT OR IGNORE INTO quorum_cloud_paper
          (trial_id,arm,epoch,evidence_json) VALUES ${group.map(()=>"(?,?,?,?)").join(",")}`).bind(...group.flatMap(t=>[pending.id,arm,t.epoch,JSON.stringify(t)])));}
    }
    writes.push(db.prepare("UPDATE quorum_cloud_trials SET state='COMPLETED',result_json=?,completed_at=? WHERE id=? AND state='FROZEN'").bind(JSON.stringify(result),now,pending.id));
    await db.batch(writes);
    return "FORWARD_WINDOW_COMPLETED";
  }
  if(rows.length<WARM+TRAIN+HOLDOUT||!validWindow(rows,tf))return "AWAITING_CONTIGUOUS_HISTORY";
  const prev=await db.prepare(`SELECT cutoff,completed_at FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? AND policy=? ORDER BY cutoff DESC LIMIT 1`).bind(...key,POLICY).first();
  if(prev&&cutoff<prev.cutoff+FORWARD*tf)return "AWAITING_NEXT_WINDOW";
  const historical=await db.prepare(`SELECT plan_json,result_json,completed_at FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? AND policy=? AND state='COMPLETED' AND completed_at<? ORDER BY cutoff DESC LIMIT 12`).bind(...key,POLICY,rows[rows.length-HOLDOUT].epoch).all();
  const observations=historical.results.flatMap(r=>{const p=JSON.parse(r.plan_json),v=JSON.parse(r.result_json);return v.adaptive&&v.adaptive.closed>=5?[{family:p.adaptive.family,score:v.adaptive.netR/v.adaptive.closed}]:[];});
  const plan=chooseCandidate(rows,observations,Math.floor(cutoff/tf));
  if(!plan)return "NO_PLAN";
  // Frozen prospectively: even already-closed candles after cutoff cannot enter future results.
  const forwardStart=Math.max(cutoff+tf,Math.ceil(now/tf)*tf);
  const id=[...key,POLICY,cutoff].join(":");
  await db.prepare(`INSERT OR IGNORE INTO quorum_cloud_trials
    (id,symbol,provider,timeframe_seconds,policy,cutoff,created_at,forward_start,state,plan_json)
    VALUES (?,?,?,?,?,?,?,?,?,?)`).bind(id,...key,POLICY,cutoff,now,forwardStart,"FROZEN",JSON.stringify(plan)).run();
  return "TRIAL_FROZEN";
}
// Private routes fail closed without an exact owner, audience, issuer and valid signature.
function decode64(s){return Uint8Array.from(atob(s.replace(/-/g,"+").replace(/_/g,"/").padEnd(Math.ceil(s.length/4)*4,"=")),c=>c.charCodeAt(0));}
export async function ownerAuthorized(request,env,fetchKeys=fetch){
  let stage="CONFIG";
  const deny=(reason)=>{console.warn("QUORUM_AUTH_DENIED",reason);return false;};
  try{
    const issuer=env.QUORUM_ACCESS_ISSUER,aud=env.QUORUM_ACCESS_AUD,email=env.QUORUM_OWNER_EMAIL;
    if(typeof issuer!=="string"||!/^https:\/\/[a-z0-9-]+\.cloudflareaccess\.com$/.test(issuer)||!aud||!email)return deny("CONFIG_INVALID");
    stage="TOKEN";
    const token=request.headers.get("Cf-Access-Jwt-Assertion");
    if(!token||token.length>12000)return deny("TOKEN_MISSING_OR_OVERSIZE");
    const parts=token.split(".");if(parts.length!==3)return deny("TOKEN_FORMAT");
    const dec=new TextDecoder(),h=JSON.parse(dec.decode(decode64(parts[0]))),p=JSON.parse(dec.decode(decode64(parts[1])));
    const now=Math.floor(Date.now()/1000);
    if(h.alg!=="RS256"||typeof h.kid!=="string")return deny("ALGORITHM_OR_KEY_ID");
    if(p.iss!==issuer)return deny("ISSUER_MISMATCH");
    if(!Array.isArray(p.aud)||!p.aud.includes(aud))return deny("AUDIENCE_MISMATCH");
    if(typeof p.email!=="string"||p.email.toLowerCase()!==email.toLowerCase())return deny("OWNER_MISMATCH");
    if(!Number.isFinite(p.exp)||p.exp<=now||(p.nbf!==undefined&&(!Number.isFinite(p.nbf)||p.nbf>now)))return deny("TOKEN_TIME");
    stage="JWKS_FETCH";
    // Use a standard AbortController for Workers runtime compatibility.
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),5000);
    let keyset;
    try{
      const res=await fetchKeys(issuer+"/cdn-cgi/access/certs",{redirect:"error",signal:controller.signal});
      if(!res.ok)return deny("JWKS_HTTP");
      stage="JWKS_PARSE";
      keyset=await res.json();
    }finally{clearTimeout(timer);}
    const jwk=keyset.keys?.find(k=>k.kid===h.kid&&k.kty==="RSA");
    if(!jwk)return deny("JWKS_KEY_MISSING");
    stage="KEY_IMPORT";
    const key=await crypto.subtle.importKey("jwk",jwk,{name:"RSASSA-PKCS1-v1_5",hash:"SHA-256"},false,["verify"]);
    stage="SIGNATURE";
    const valid=await crypto.subtle.verify("RSASSA-PKCS1-v1_5",key,decode64(parts[2]),new TextEncoder().encode(parts[0]+"."+parts[1]));
    return valid||deny("SIGNATURE_INVALID");
  }catch{return deny(stage+"_EXCEPTION");}
}
// Trust only the platform-supplied Access context, never client identity headers.
export async function authorizeOwnerRequest(request,env,ctx){
  if(!ctx?.access)return ownerAuthorized(request,env);
  const deny=reason=>{console.warn("QUORUM_AUTH_DENIED",reason);return false;};
  try{
    const aud=env.QUORUM_ACCESS_AUD,email=env.QUORUM_OWNER_EMAIL;
    if(typeof aud!=="string"||!aud||typeof email!=="string"||!email)return deny("NATIVE_CONFIG_INVALID");
    if(ctx.access.aud!==aud)return deny("NATIVE_AUDIENCE_MISMATCH");
    const identity=await ctx.access.getIdentity();
    if(typeof identity?.email!=="string"||identity.email.toLowerCase()!==email.toLowerCase())
      return deny("NATIVE_OWNER_MISMATCH");
    console.info("QUORUM_AUTH_ACCEPTED","NATIVE_ACCESS");
    return true;
  }catch{return deny("NATIVE_IDENTITY_EXCEPTION");}
}
async function dashboardData(db,url){
  const symbol=url.searchParams.get("symbol")||"STEP_INDEX",tf=Number(url.searchParams.get("tf")||300);
  if(!allowedFocus(symbol,tf))throw Error("INVALID_STREAM");
  const key=[symbol,"DERIV_PUBLIC",tf];
  const [streams,workers,candles,trials]=await Promise.all([
    db.prepare(`SELECT m.symbol,m.timeframe_seconds,m.enabled,c.status,c.last_candle_epoch,c.last_attempt_at,c.last_success_at,c.failure_count FROM quorum_markets m LEFT JOIN quorum_collectors c ON c.symbol=m.symbol AND c.provider=m.provider AND c.timeframe_seconds=m.timeframe_seconds WHERE m.provider='DERIV_PUBLIC' AND ((m.symbol IN ('STEP_INDEX','US30') AND m.timeframe_seconds=300) OR (m.symbol='XAUUSD' AND m.timeframe_seconds IN (300,900))) ORDER BY m.symbol,m.timeframe_seconds`).all(),
    db.prepare("SELECT worker_id,status,heartbeat_at FROM quorum_workers LIMIT 20").all(),
    db.prepare("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY epoch DESC LIMIT 80").bind(...key).all(),
    db.prepare("SELECT id,state,cutoff,created_at,forward_start,completed_at,plan_json,result_json FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY cutoff DESC LIMIT 8").bind(...key).all()
  ]);
  return {streams:streams.results,workers:workers.results,candles:candles.results.reverse(),trials:trials.results,policy:POLICY,costModel:"HYPOTHETICAL_ATR_10_PERCENT",trading_enabled:false};
}

const DASHBOARD = "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>Quorum AI | Research Cloud</title><style>\n:root{color-scheme:dark;--bg:#0b1220;--panel:#121d2f;--line:#25334a;--muted:#a4b5cb;--teal:#57dfc5;--gold:#f2c478}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:#eaf1fb;font:14px system-ui,sans-serif}a{color:var(--teal)}.layout{display:grid;grid-template-columns:224px 1fr;min-height:100vh}aside{background:#0e1727;border-right:1px solid var(--line);padding:26px 20px} .brand{font-size:22px;font-weight:800;letter-spacing:.12em}.brand b{color:var(--teal)}small,.muted{color:var(--muted)}nav{display:grid;gap:8px;margin:38px 0}nav a,nav span{padding:12px;border-radius:8px;color:var(--muted);text-decoration:none}nav a{color:var(--teal);background:#17313a}main{padding:30px;max-width:1600px;width:100%;margin:auto}header{display:flex;justify-content:space-between;align-items:center;gap:15px;flex-wrap:wrap}h1{font-size:28px;margin:7px 0}h2{font-size:18px;margin:0 0 14px}.eyebrow{font-size:11px;letter-spacing:.15em;text-transform:uppercase;color:var(--teal)}.chip{border:1px solid var(--line);padding:8px 12px;border-radius:20px;color:var(--teal);font-size:12px}.cards{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin:24px 0}.panel,.market{border:1px solid var(--line);background:var(--panel);border-radius:14px;padding:20px}.market h3{font-size:19px;margin:12px 0}.gold{color:var(--gold)}.metric{font-size:22px;font-weight:700;margin:10px 0}.grid{display:grid;grid-template-columns:2fr 1fr;gap:14px}.chart{height:240px;background:repeating-linear-gradient(0deg,transparent 0 47px,#223047 48px 49px),repeating-linear-gradient(90deg,transparent 0 79px,#223047 80px 81px);border:1px solid var(--line);display:grid;place-content:center;text-align:center;padding:15px;border-radius:9px}.chart strong{background:var(--panel);padding:10px;border-radius:8px}.statusrow{display:flex;justify-content:space-between;gap:10px;padding:14px 0;border-bottom:1px solid var(--line);overflow-wrap:anywhere}.statusrow:last-child{border:0}.statusrow strong{font-size:12px;text-align:right}.lower{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:14px}footer{padding:20px 0;color:var(--muted);font-size:12px}button{border:1px solid var(--line);background:#193342;color:var(--teal);padding:9px 14px;border-radius:7px;cursor:pointer}button:focus-visible,a:focus-visible{outline:2px solid var(--teal)}@media(max-width:1050px){.layout{grid-template-columns:185px 1fr}.cards{grid-template-columns:repeat(2,1fr)}main{padding:20px}.grid{grid-template-columns:1fr}}@media(max-width:640px){.layout{display:block}aside{padding:16px 20px}nav{display:flex;overflow:auto;margin:14px 0 0;white-space:nowrap}nav a,nav span{padding:8px}main{padding:16px}.lower{grid-template-columns:1fr}.market,.panel{padding:14px}.market h3{font-size:17px}h1{font-size:24px}}\n</style></head><body><div class=\"layout\"><aside><div class=\"brand\">QUORUM <b>AI</b></div><small>Autonomous market research</small><nav aria-label=\"Research workspace\"><a href=\"#overview\">Overview</a><a href=\"#markets\">Market data</a><a href=\"#health\">System health</a><span>Research agents · planned</span><span>Strategy lab · planned</span><span>Learning · planned</span><span>Virtual portfolio · planned</span></nav><small>Independent research environment<br>Read only / no real orders</small></aside><main id=\"overview\"><header><div><div class=\"eyebrow\">Cloud research workspace</div><h1>Research overview</h1><div class=\"muted\">Three instruments. Four research streams.</div></div><div class=\"chip\">REAL ORDERS DISABLED</div></header><section class=\"cards\" id=\"markets\" aria-label=\"Market streams\"><article class=\"market\"><small>SYNTHETIC / M5</small><h3>Step Index</h3><div class=\"metric\">—</div><small>Feed verification pending</small></article><article class=\"market\"><small>METALS / M5</small><h3 class=\"gold\">XAUUSD</h3><div class=\"metric\">—</div><small>Feed verification pending</small></article><article class=\"market\"><small>METALS / M15</small><h3 class=\"gold\">XAUUSD</h3><div class=\"metric\">—</div><small>Feed verification pending</small></article><article class=\"market\"><small>INDEX / M5</small><h3>US30</h3><div class=\"metric\">—</div><small>Feed verification pending</small></article></section><section class=\"grid\"><article class=\"panel\"><div class=\"eyebrow\">Market workspace</div><h2>Price action</h2><label>Stream <select id=\"stream\"><option value=\"STEP_INDEX:300\">Step Index M5</option><option value=\"XAUUSD:300\">XAUUSD M5</option><option value=\"XAUUSD:900\">XAUUSD M15</option><option value=\"US30:300\">US30 M5</option></select></label><div class=\"chart\" id=\"chart\"><strong>Awaiting verified market data</strong><small>Owner-authenticated market chart</small></div><p id=\"privateStatus\" class=\"muted\" role=\"status\">Owner data not loaded.</p><pre id=\"streamInfo\" style=\"white-space:pre-wrap;overflow-wrap:anywhere\"></pre></article><article class=\"panel\" id=\"health\"><div class=\"eyebrow\">Live health</div><h2>Cloud infrastructure</h2><div class=\"statusrow\"><span>Worker</span><strong id=\"worker\">Checking</strong></div><div class=\"statusrow\"><span>Database</span><strong id=\"db\">Checking</strong></div><div class=\"statusrow\"><span>Collector code</span><strong id=\"collector\">Checking</strong></div><div class=\"statusrow\"><span>Research engine</span><strong id=\"research\">Pending</strong></div><div class=\"statusrow\"><span>Continuous learning</span><strong id=\"learning\">Pending</strong></div><button id=\"refresh\" type=\"button\">Refresh health</button><p class=\"muted\" id=\"checked\" role=\"status\">No health response yet.</p></article></section><section class=\"lower\"><article class=\"panel\"><div class=\"eyebrow\">Strategy evidence</div><h2>Champion / challenger</h2><p class=\"muted\" id=\"trials\">No validated cloud experiments yet.</p></article><article class=\"panel\"><div class=\"eyebrow\">Risk & safety</div><h2>Virtual portfolio</h2><p class=\"muted\" id=\"paper\">No prospective paper outcomes yet. No real broker credentials or order routing.</p></article></section><footer>QUORUM AI · Cloudflare Workers + D1 · Public setup overview only. Private research data and trading records are not exposed.</footer></main></div><script>\nconst set=(id,value)=>document.getElementById(id).textContent=value;\nasync function refresh(){const btn=document.getElementById('refresh');btn.disabled=true;try{const r=await fetch('/api/health',{cache:'no-store'});const d=await r.json();set('worker',r.ok&&d.worker_status==='ONLINE'?'ONLINE':'UNVERIFIED');set('db',d.database_status==='CONNECTED'?'CONNECTED':'UNVERIFIED');set('collector',r.ok&&d.version==='cloud-focus-v5.5'?'INSTALLED / NOT FEED VERIFIED':'UNVERIFIED');set('research',d.research_engine||'UNVERIFIED');set('learning',d.continuous_learning||'UNVERIFIED');set('checked','Last checked: '+new Date().toLocaleString('en-PH',{timeZone:'Asia/Manila'})+' PHT');}catch{for(const id of ['worker','db','collector','research','learning'])set(id,'UNVERIFIED');set('checked','Health check unavailable.');}finally{btn.disabled=false}}\nasync function loadResearch(){\n const [symbol,tf]=document.getElementById('stream').value.split(':');\n const chart=document.getElementById('chart');chart.replaceChildren();chart.textContent='Awaiting verified market data';\n set('streamInfo','');set('trials','No validated cloud experiments yet.');set('paper','No prospective paper outcomes yet.');\n try{const r=await fetch('/api/research?symbol='+encodeURIComponent(symbol)+'&tf='+tf,{cache:'no-store'});\n if(!r.ok){set('privateStatus',r.status===403?'Owner authentication required.':'Research unavailable.');return;}\n const d=await r.json();set('privateStatus','Owner data loaded · '+d.policy+' · '+d.costModel);\n set('streamInfo',d.streams.map(x=>x.symbol+' M'+x.timeframe_seconds/60+' | '+(x.enabled?(x.status||'NO_ATTEMPT'):'DISABLED')+' | '+(x.last_candle_epoch?new Date(x.last_candle_epoch*1000).toISOString():'—')).join('\\n')+'\\n'+d.workers.map(w=>w.worker_id+' | '+w.status).join('\\n'));\n const rows=d.candles;if(rows.length){const lo=Math.min(...rows.map(x=>x.low)),hi=Math.max(...rows.map(x=>x.high)),range=hi-lo||1;\n const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');svg.setAttribute('viewBox','0 0 640 220');svg.setAttribute('width','100%');svg.setAttribute('aria-label','Stored closed candles, sequential bars');const y=v=>12+196*(hi-v)/range;\n rows.forEach((b,i)=>{const x=12+(616/rows.length)*(i+.5),color=b.close>=b.open?'#57dfc5':'#ef8181',line=document.createElementNS(ns,'line');for(const [k,v] of Object.entries({x1:x,x2:x,y1:y(b.high),y2:y(b.low),stroke:color}))line.setAttribute(k,v);svg.append(line);const rect=document.createElementNS(ns,'rect');for(const [k,v] of Object.entries({x:x-2,y:Math.min(y(b.open),y(b.close)),width:4,height:Math.max(1,Math.abs(y(b.open)-y(b.close))),fill:color}))rect.setAttribute(k,v);svg.append(rect);});chart.replaceChildren(svg);}\n const latest=d.trials[0];if(latest){const plan=JSON.parse(latest.plan_json);set('trials',latest.state+' | adaptive: '+(plan.adaptive?.family||'none')+' | static control: '+(plan.control?.family||'none')+' | holdout is historical, not proof.');}\n const complete=d.trials.find(t=>t.state==='COMPLETED');if(complete){const v=JSON.parse(complete.result_json);set('paper',v.outcome+' | adaptive closed: '+(v.adaptive?.closed??0)+' | control closed: '+(v.control?.closed??0)+' | normalized hypothetical accounts only.');}\n }catch{set('privateStatus','Owner research data unavailable.');}}\ndocument.getElementById('stream').addEventListener('change',loadResearch);document.getElementById('refresh').addEventListener('click',()=>{refresh();loadResearch()});refresh();loadResearch();\n</script></body></html>";
