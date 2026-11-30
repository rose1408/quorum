// Quorum cloud phase 1: read-only public health; scheduled, bounded Kraken ingestion.
const PAIRS = Object.freeze({
  BTCUSD: "BTC/USD", ETHUSD: "ETH/USD",
  LTCUSD: "LTC/USD", XRPUSD: "XRP/USD"
});
const DERIV = Object.freeze({STEP_INDEX:"stpRNG", US30:"OTC_DJI", XAUUSD:"frxXAUUSD"});
const TF = 300;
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
async function derivRequest(symbol) {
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
        granularity:TF,count:LIMIT+2,req_id:1}));
    } catch(e){finish(e);}
  });
}

export function parseDeriv(payload,symbol,now,last=null,continuous=false) {
  if(payload?.error || payload?.msg_type!=="candles" || payload.req_id!==1 ||
      payload.echo_req?.ticks_history!==symbol || Number(payload.echo_req?.granularity)!==TF ||
      !Array.isArray(payload.candles) || !payload.candles.length || payload.candles.length>LIMIT+2)
    throw new Error("PROVIDER_RESPONSE_INVALID");
  let previous=0;
  const rows=[];
  for(const r of payload.candles){
    const raw=[r?.epoch,r?.open,r?.high,r?.low,r?.close];
    if(raw.some(v=>v===null||v===""||!["string","number"].includes(typeof v)))
      throw new Error("INVALID_CANDLE");
    const [t,o,h,l,c]=raw.map(Number);
    if(!Number.isSafeInteger(t)||t<=previous||t<=0||t%TF||
        ![o,h,l,c].every(Number.isFinite)||l<=0||h<Math.max(o,c)||l>Math.min(o,c)||h<l)
      throw new Error("INVALID_CANDLE");
    previous=t;
    if(t+TF<=now&&(last===null||t>last))rows.push([t,o,h,l,c,null]);
  }
  const selected=last===null?rows.slice(-LIMIT):rows.slice(0,LIMIT);
  let prior=last,gap=false;
  for(const row of selected){
    if(prior!==null&&row[0]!==prior+TF)gap=true;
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
    SELECT m.symbol, m.provider, m.provider_symbol, c.last_candle_epoch
    FROM quorum_markets m LEFT JOIN quorum_collectors c
      ON c.symbol=m.symbol AND c.provider=m.provider
      AND c.timeframe_seconds=m.timeframe_seconds
    WHERE m.enabled=1 AND m.provider='DERIV_PUBLIC'
      AND m.symbol IN ('STEP_INDEX','US30','XAUUSD')
      AND m.timeframe_seconds=300
    ORDER BY COALESCE(c.last_attempt_at,0),m.symbol LIMIT 1
  `).first();
  if (!market) return;
  const symbol=market.symbol, pair=DERIV[symbol];
  const key=[symbol,market.provider,TF];
  await db.prepare(`
    INSERT INTO quorum_collectors
      (symbol,provider,timeframe_seconds,last_attempt_at,status)
    VALUES (?,?,?,?,'COLLECTING')
    ON CONFLICT(symbol,provider,timeframe_seconds)
    DO UPDATE SET last_attempt_at=excluded.last_attempt_at,status='COLLECTING'
  `).bind(...key,now).run();
  try {
    if (!pair || pair!==market.provider_symbol) throw new Error("MARKET_MAPPING_INVALID");
    const last=market.last_candle_epoch ?? null;
    const payload=await derivRequest(pair);
    const {candles,gap}=parseDeriv(payload,pair,now,last,symbol==="STEP_INDEX");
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
      now-(latest+TF)>900?"STALE_OR_MARKET_CLOSED_UNVERIFIED":"ONLINE";
    if(gap) statements.push(db.prepare(`
      INSERT INTO quorum_system_events(event_type,component,severity,message)
      VALUES ('CANDLE_GAP',?,'WARNING','Session-market gap requires calendar validation')
    `).bind(symbol));
    statements.push(db.prepare(`
      UPDATE quorum_collectors
      SET last_candle_epoch=MAX(COALESCE(last_candle_epoch,0),?),
          last_success_at=?,status=?,failure_count=0
      WHERE symbol=? AND provider=? AND timeframe_seconds=?
    `).bind(latest,now,status,...key));
    await db.batch(statements);
  } catch (error) {
    const known=["PROVIDER_RESPONSE_INVALID","PROVIDER_ROW_COUNT","INVALID_CANDLE",
      "HISTORY_GAP","MARKET_MAPPING_INVALID","PROVIDER_HTTP_ERROR","NO_CLOSED_CANDLES",
      "DERIV_UPGRADE_FAILED","DERIV_TIMEOUT","DERIV_SOCKET_ERROR","DERIV_SOCKET_CLOSED"];
    const status=known.includes(error?.message)?error.message:"COLLECTION_FAILED";
    await db.prepare(`
      UPDATE quorum_collectors SET status=?,failure_count=failure_count+1
      WHERE symbol=? AND provider=? AND timeframe_seconds=?
    `).bind(status,...key).run();
    console.warn("Quorum collector blocked",symbol,status);
  }
}

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    if (request.method!=="GET") return new Response("Method not allowed",{status:405});
    if (path!=="/" && path!=="/api/health") return new Response("Not found",{status:404});
    const headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"};
    try {
      const r=await env.RESEARCH_DB.prepare("SELECT 1 AS connected").first();
      if (r?.connected!==1) throw new Error("DB");
      return Response.json({application:"Quorum AI",environment:"CLOUD",worker_status:"ONLINE",
        database_status:"CONNECTED",collector:"DERIV_FOCUS_HANDLER_INSTALLED",
        research_engine:"PENDING",continuous_learning:"PENDING",trading_enabled:false},{headers});
    } catch {
      return Response.json({application:"Quorum AI",database_status:"CONNECTION_FAILED",
        trading_enabled:false},{status:503,headers});
    }
  },
  async scheduled(controller,env) {
    await collectOne(env);
  }
};
