// Quorum cloud V4: public dashboard shell and bounded read-only market ingestion.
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
async function derivRequest(symbol,tf) {
  const res = await fetch("https://api.derivws.com/trading/v1/options/ws/public", {
    headers:{Upgrade:"websocket"},redirect:"error",signal:AbortSignal.timeout(12000)
  });
  if (res.status!==101 || !res.webSocket) throw new Error("DERIV_UPGRADE_FAILED");
  const ws=res.webSocket;
  return await new Promise((resolve,reject)=>{
    let done=false;
    const timer=setTimeout(()=>finish(new Error("DERIV_TIMEOUT")),12000);
    function finish(error,value) {
      if(done)return;
      done=true;clearTimeout(timer);
      try{ws.close(1000,"complete");}catch{}
      if(error)reject(error);else resolve(value);
    }
    ws.addEventListener("message",event=>{
      try {
        if(typeof event.data!=="string" || event.data.length>200000)
          throw new Error("PROVIDER_RESPONSE_INVALID");
        finish(null,JSON.parse(event.data));
      } catch(e){finish(e);}
    });
    ws.addEventListener("error",()=>finish(new Error("DERIV_SOCKET_ERROR")));
    ws.addEventListener("close",()=>finish(new Error("DERIV_SOCKET_CLOSED")));
    try {
      ws.accept();
      ws.send(JSON.stringify({ticks_history:symbol,style:"candles",end:"latest",
        granularity:tf,count:LIMIT+2,req_id:1}));
    } catch(e){finish(e);}
  });
}

export function parseDeriv(payload,symbol,now,last=null,continuous=false,tf=300) {
  if(tf!==300&&tf!==900)throw new Error("TIMEFRAME_INVALID");
  if(payload?.error || payload?.msg_type!=="candles" || payload.req_id!==1 ||
      payload.echo_req?.ticks_history!==symbol || Number(payload.echo_req?.granularity)!==tf ||
      !Array.isArray(payload.candles) || !payload.candles.length || payload.candles.length>LIMIT+2)
    throw new Error("PROVIDER_RESPONSE_INVALID");
  let previous=0;
  const rows=[];
  for(const r of payload.candles){
    const raw=[r?.epoch,r?.open,r?.high,r?.low,r?.close];
    if(raw.some(v=>v===null||v===""||!["string","number"].includes(typeof v)))
      throw new Error("INVALID_CANDLE");
    const [t,o,h,l,c]=raw.map(Number);
    if(!Number.isSafeInteger(t)||t<=previous||t<=0||t%tf||
        ![o,h,l,c].every(Number.isFinite)||l<=0||h<Math.max(o,c)||l>Math.min(o,c)||h<l)
      throw new Error("INVALID_CANDLE");
    previous=t;
    if(t+tf<=now&&(last===null||t>last))rows.push([t,o,h,l,c,null]);
  }
  const selected=last===null?rows.slice(-LIMIT):rows.slice(0,LIMIT);
  let prior=last,gap=false;
  for(const row of selected){
    if(prior!==null&&row[0]!==prior+tf)gap=true;
    prior=row[0];
  }
  if(gap&&continuous)throw new Error("HISTORY_GAP");
  // Session-market gaps are flagged, not assumed to be legitimate exchange closures.
  return {candles:selected,gap};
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
  try {
    if (!pair || pair!==market.provider_symbol || !allowedFocus(symbol,tf)) throw new Error("MARKET_MAPPING_INVALID");
    const last=market.last_candle_epoch ?? null;
    const payload=await derivRequest(pair,tf);
    const {candles,gap}=parseDeriv(payload,pair,now,last,symbol==="STEP_INDEX",tf);
    if (!candles.length && last===null) throw new Error("NO_CLOSED_CANDLES");
    const latest=candles.at(-1)?.[0] ?? last;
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
    await db.batch(statements);
    return status;
  } catch (error) {
    const known=["PROVIDER_RESPONSE_INVALID","PROVIDER_ROW_COUNT","INVALID_CANDLE",
      "HISTORY_GAP","MARKET_MAPPING_INVALID","PROVIDER_HTTP_ERROR","NO_CLOSED_CANDLES",
      "DERIV_UPGRADE_FAILED","DERIV_TIMEOUT","DERIV_SOCKET_ERROR","DERIV_SOCKET_CLOSED"];
    const status=known.includes(error?.message)?error.message:"COLLECTION_FAILED";
    await db.prepare(`
      UPDATE quorum_collectors SET status=?,failure_count=failure_count+1
      WHERE symbol=? AND provider=? AND timeframe_seconds=?
    `).bind(status,...key).run();
    console.warn("Quorum collector blocked",symbol,tf,status);
    return status;
  }
}

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    if (request.method!=="GET") return new Response("Method not allowed",{status:405});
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
        version:"cloud-focus-v4",focus:FOCUS,dashboard:"/dashboard",
        research_engine:"PENDING",continuous_learning:"PENDING",trading_enabled:false},{headers});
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
      const status=await collectOne(env);
      await db.prepare("UPDATE quorum_workers SET status=?,heartbeat_at=? WHERE worker_id='cloud-market-collector'")
        .bind(status,Math.floor(Date.now()/1000)).run();
    } catch(error) {
      await db.prepare("UPDATE quorum_workers SET status='SCHEDULER_FAILED',heartbeat_at=? WHERE worker_id='cloud-market-collector'")
        .bind(Math.floor(Date.now()/1000)).run();
      throw error;
    }
  }
};

const DASHBOARD = "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>Quorum AI | Research Cloud</title><style>\n:root{color-scheme:dark;--bg:#0b1220;--panel:#121d2f;--line:#25334a;--muted:#a4b5cb;--teal:#57dfc5;--gold:#f2c478}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:#eaf1fb;font:14px system-ui,sans-serif}a{color:var(--teal)}.layout{display:grid;grid-template-columns:224px 1fr;min-height:100vh}aside{background:#0e1727;border-right:1px solid var(--line);padding:26px 20px} .brand{font-size:22px;font-weight:800;letter-spacing:.12em}.brand b{color:var(--teal)}small,.muted{color:var(--muted)}nav{display:grid;gap:8px;margin:38px 0}nav a,nav span{padding:12px;border-radius:8px;color:var(--muted);text-decoration:none}nav a{color:var(--teal);background:#17313a}main{padding:30px;max-width:1600px;width:100%;margin:auto}header{display:flex;justify-content:space-between;align-items:center;gap:15px;flex-wrap:wrap}h1{font-size:28px;margin:7px 0}h2{font-size:18px;margin:0 0 14px}.eyebrow{font-size:11px;letter-spacing:.15em;text-transform:uppercase;color:var(--teal)}.chip{border:1px solid var(--line);padding:8px 12px;border-radius:20px;color:var(--teal);font-size:12px}.cards{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin:24px 0}.panel,.market{border:1px solid var(--line);background:var(--panel);border-radius:14px;padding:20px}.market h3{font-size:19px;margin:12px 0}.gold{color:var(--gold)}.metric{font-size:22px;font-weight:700;margin:10px 0}.grid{display:grid;grid-template-columns:2fr 1fr;gap:14px}.chart{height:240px;background:repeating-linear-gradient(0deg,transparent 0 47px,#223047 48px 49px),repeating-linear-gradient(90deg,transparent 0 79px,#223047 80px 81px);border:1px solid var(--line);display:grid;place-content:center;text-align:center;padding:15px;border-radius:9px}.chart strong{background:var(--panel);padding:10px;border-radius:8px}.statusrow{display:flex;justify-content:space-between;gap:10px;padding:14px 0;border-bottom:1px solid var(--line);overflow-wrap:anywhere}.statusrow:last-child{border:0}.statusrow strong{font-size:12px;text-align:right}.lower{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:14px}footer{padding:20px 0;color:var(--muted);font-size:12px}button{border:1px solid var(--line);background:#193342;color:var(--teal);padding:9px 14px;border-radius:7px;cursor:pointer}button:focus-visible,a:focus-visible{outline:2px solid var(--teal)}@media(max-width:1050px){.layout{grid-template-columns:185px 1fr}.cards{grid-template-columns:repeat(2,1fr)}main{padding:20px}.grid{grid-template-columns:1fr}}@media(max-width:640px){.layout{display:block}aside{padding:16px 20px}nav{display:flex;overflow:auto;margin:14px 0 0;white-space:nowrap}nav a,nav span{padding:8px}main{padding:16px}.lower{grid-template-columns:1fr}.market,.panel{padding:14px}.market h3{font-size:17px}h1{font-size:24px}}\n</style></head><body><div class=\"layout\"><aside><div class=\"brand\">QUORUM <b>AI</b></div><small>Autonomous market research</small><nav aria-label=\"Research workspace\"><a href=\"#overview\">Overview</a><a href=\"#markets\">Market data</a><a href=\"#health\">System health</a><span>Research agents · planned</span><span>Strategy lab · planned</span><span>Learning · planned</span><span>Virtual portfolio · planned</span></nav><small>Independent research environment<br>Read only / no real orders</small></aside><main id=\"overview\"><header><div><div class=\"eyebrow\">Cloud research workspace</div><h1>Research overview</h1><div class=\"muted\">Three instruments. Four research streams.</div></div><div class=\"chip\">REAL ORDERS DISABLED</div></header><section class=\"cards\" id=\"markets\" aria-label=\"Market streams\"><article class=\"market\"><small>SYNTHETIC / M5</small><h3>Step Index</h3><div class=\"metric\">—</div><small>Feed verification pending</small></article><article class=\"market\"><small>METALS / M5</small><h3 class=\"gold\">XAUUSD</h3><div class=\"metric\">—</div><small>Feed verification pending</small></article><article class=\"market\"><small>METALS / M15</small><h3 class=\"gold\">XAUUSD</h3><div class=\"metric\">—</div><small>Feed verification pending</small></article><article class=\"market\"><small>INDEX / M5</small><h3>US30</h3><div class=\"metric\">—</div><small>Feed verification pending</small></article></section><section class=\"grid\"><article class=\"panel\"><div class=\"eyebrow\">Market workspace</div><h2>Price action</h2><div class=\"chart\"><strong>Awaiting verified market data</strong><small>Chart integration pending</small></div></article><article class=\"panel\" id=\"health\"><div class=\"eyebrow\">Live health</div><h2>Cloud infrastructure</h2><div class=\"statusrow\"><span>Worker</span><strong id=\"worker\">Checking</strong></div><div class=\"statusrow\"><span>Database</span><strong id=\"db\">Checking</strong></div><div class=\"statusrow\"><span>Collector code</span><strong id=\"collector\">Checking</strong></div><div class=\"statusrow\"><span>Research engine</span><strong id=\"research\">Pending</strong></div><div class=\"statusrow\"><span>Continuous learning</span><strong id=\"learning\">Pending</strong></div><button id=\"refresh\" type=\"button\">Refresh health</button><p class=\"muted\" id=\"checked\" role=\"status\">No health response yet.</p></article></section><section class=\"lower\"><article class=\"panel\"><div class=\"eyebrow\">Strategy evidence</div><h2>Champion / challenger</h2><p class=\"muted\">No validated cloud experiments yet. Historical and prospective outcomes will be reported separately.</p></article><article class=\"panel\"><div class=\"eyebrow\">Risk & safety</div><h2>Virtual portfolio</h2><p class=\"muted\">Paper-trading engine pending. No real broker credentials or order routing.</p></article></section><footer>QUORUM AI · Cloudflare Workers + D1 · Public setup overview only. Private research data and trading records are not exposed.</footer></main></div><script>\nconst set=(id,value)=>document.getElementById(id).textContent=value;\nasync function refresh(){const btn=document.getElementById('refresh');btn.disabled=true;try{const r=await fetch('/api/health',{cache:'no-store'});const d=await r.json();set('worker',r.ok&&d.worker_status==='ONLINE'?'ONLINE':'UNVERIFIED');set('db',d.database_status==='CONNECTED'?'CONNECTED':'UNVERIFIED');set('collector',r.ok&&d.version==='cloud-focus-v4'?'INSTALLED / NOT FEED VERIFIED':'UNVERIFIED');set('research',d.research_engine||'UNVERIFIED');set('learning',d.continuous_learning||'UNVERIFIED');set('checked','Last checked: '+new Date().toLocaleString('en-PH',{timeZone:'Asia/Manila'})+' PHT');}catch{for(const id of ['worker','db','collector','research','learning'])set(id,'UNVERIFIED');set('checked','Health check unavailable.');}finally{btn.disabled=false}}\ndocument.getElementById('refresh').addEventListener('click',refresh);refresh();\n</script></body></html>";
