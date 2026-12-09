// Fetches Step Index M5 candles from Deriv's public feed and stores the missing closed bars in the Quorum D1 database.
// Runs on GitHub Actions so Deriv sees GitHub's address instead of Cloudflare's shared one. Read-only market data:
// no orders, no Deriv account, no Deriv credentials. Needs CF_ACCOUNT_ID, CF_D1_DATABASE_ID and CF_API_TOKEN
// (a Cloudflare token limited to editing this one D1 database), all supplied as GitHub secrets.
import {derivRequest,parseDeriv,missingClosedBars} from "../worker.mjs";

const SYMBOL="STEP_INDEX",PAIR="stpRNG",PROVIDER="DERIV_PUBLIC",TF=300,WORKER_ID="github-deriv-collector";

// Bounded, sanitized D1 failure. The message stays a short token (D1_HTTP_<status>, or D1_QUOTA_EXCEEDED for the free-tier
// read/write limit) so heartbeats and logs stay safe; the first API error code/message goes in .detail, with the token and
// anything long or secret-looking removed. SQL text and bound parameters are never included.
export function d1Failure(status,body,token=""){
  const first=Array.isArray(body?.errors)?body.errors[0]:null;
  let text=String(first?.message??"").replace(/\s+/g," ");
  if(token)text=text.split(token).join("[redacted]");
  text=text.replace(/\b[A-Za-z0-9_-]{32,}\b/g,"[redacted]").slice(0,200);
  const quota=/exceeded[^.]*\b(free tier|daily)[^.]*limit|row (read|written?) limit|rows? (read|written) limit/i.test(text);
  const error=Error(quota?"D1_QUOTA_EXCEEDED":"D1_HTTP_"+status);
  error.status=status;error.code=Number.isFinite(first?.code)?first.code:null;error.detail=text||null;
  return error;
}

export function d1Client({accountId,databaseId,token},fetcher=globalThis.fetch){
  const usage={reads:0,writes:0};
  const query=async function(sql,params=[]){
    const r=await fetcher(`https://api.cloudflare.com/client/v4/accounts/${accountId}/d1/database/${databaseId}/query`,
      {method:"POST",headers:{Authorization:"Bearer "+token,"Content-Type":"application/json"},body:JSON.stringify({sql,params})});
    const body=await r.json().catch(()=>null);
    if(!r.ok||!body?.success)throw d1Failure(r.status,body,token);
    const meta=body.result?.[0]?.meta;usage.reads+=Number(meta?.rows_read)||0;usage.writes+=Number(meta?.rows_written)||0;
    return body.result?.[0]?.results??[];
  };
  query.usage=usage;
  return query;
}

// One small write per collector pass records the rows this collector read/wrote into quorum_read_budget (the Worker reads the sum).
// Failures are ignored (table not migrated yet, D1 down) and never affect collection.
export async function flushUsage(query,source,now=Math.floor(Date.now()/1000)){
  const u=query?.usage;if(!u||(!u.reads&&!u.writes))return false;
  const out={reads:u.reads,writes:u.writes};u.reads=0;u.writes=0;
  try{
    await query("INSERT INTO quorum_read_budget(day,source,rows_read,rows_written,updated_at) VALUES (?,?,?,?,?) ON CONFLICT(day,source) DO UPDATE SET rows_read=rows_read+excluded.rows_read,rows_written=rows_written+excluded.rows_written,updated_at=excluded.updated_at",
      [new Date(now*1000).toISOString().slice(0,10),source,out.reads,out.writes,now]);
    return true;
  }catch{u.reads+=out.reads;u.writes+=out.writes;return false;}
}

export async function run({query,now=Math.floor(Date.now()/1000),request=derivRequest}){
  const key=[SYMBOL,PROVIDER,TF];
  const beat=(status)=>query("INSERT INTO quorum_workers(worker_id,worker_type,status,heartbeat_at) VALUES (?,?,?,?) ON CONFLICT(worker_id) DO UPDATE SET status=excluded.status,heartbeat_at=excluded.heartbeat_at",[WORKER_ID,"collector",status,now]);
  let payload;
  try{payload=await request(PAIR,TF);}
  catch(error){
    const msg=String(error?.message??"").replace(/[^A-Za-z0-9_]/g,"").slice(0,64)||"DERIV_ERROR";
    // Failure is recorded without touching the Cloudflare poller's own circuit; it simply resumes as fallback.
    await beat("FAILED_"+msg);
    return {ok:false,status:msg};
  }
  const parsed=parseDeriv(payload,PAIR,now,null,true,TF);
  if(!parsed.candles.length){await beat("NO_CLOSED_CANDLES");return {ok:false,status:"NO_CLOSED_CANDLES"};}
  const first=parsed.candles[0][0],last=parsed.candles.at(-1)[0];
  const known=await query("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch>=? AND epoch<=?",[...key,first,last]);
  const state=(await query("SELECT last_candle_epoch FROM quorum_collectors WHERE symbol=? AND provider=? AND timeframe_seconds=?",key))[0];
  const repair=missingClosedBars(parsed.candles,known,state?.last_candle_epoch??null,TF);
  for(let i=0;i<repair.missing.length;i+=8){
    const chunk=repair.missing.slice(i,i+8);
    await query("INSERT OR IGNORE INTO quorum_candles(symbol,provider,timeframe_seconds,epoch,open,high,low,close,volume) VALUES "+chunk.map(()=>"(?,?,?,?,?,?,?,?,?)").join(","),chunk.flatMap(r=>[...key,...r]));
  }
  const status=repair.conflicts?"DATA_REVISION_CONFLICT":now-(last+TF)>Math.max(900,3*TF)?"STALE_OR_MARKET_CLOSED_UNVERIFIED":"ONLINE";
  await query("INSERT INTO quorum_collectors(symbol,provider,timeframe_seconds,last_candle_epoch,last_success_at,last_attempt_at,status,failure_count) VALUES (?,?,?,?,?,?,?,0) ON CONFLICT(symbol,provider,timeframe_seconds) DO UPDATE SET last_candle_epoch=MAX(COALESCE(last_candle_epoch,0),excluded.last_candle_epoch),last_success_at=excluded.last_success_at,last_attempt_at=excluded.last_attempt_at,status=excluded.status,failure_count=0",[...key,last,now,now,status]);
  if(repair.conflicts)await query("INSERT INTO quorum_system_events(event_type,component,severity,message) VALUES ('CANDLE_REVISION_CONFLICT',?,'WARNING',?)",[SYMBOL+":"+TF,repair.conflicts+" provider revisions differ from stored evidence; originals preserved"]);
  await beat(status);
  return {ok:true,status,inserted:repair.missing.length,conflicts:repair.conflicts};
}

// Long-running mode for GitHub Actions: GitHub's own scheduler proved unreliable for this repository, so one job
// keeps collecting every 5 minutes (and the news calendar every 15) for a bounded time, then the workflow starts the next job.
// A rate-limit answer (HTTP 429 at the socket upgrade, or a RateLimit error code) widens the wait before the next request:
// 5, 10, 20, 40 then 60 minutes at most, and any success resets it. Other failures keep the normal 5-minute cadence.
// The WebSocket client exposes no response headers, so a Retry-After value cannot be read; the bounded backoff is the substitute.
export const isRateLimited=text=>/(^|[^0-9])429([^0-9]|$)|rate.?limit|too.?many/i.test(String(text??""));
export const backoffSeconds=fails=>fails>0?Math.min(300*2**(fails-1),3600):0;

export async function loop({query,minutes,now=()=>Math.floor(Date.now()/1000),sleep=ms=>new Promise(r=>setTimeout(r,ms)),request,newsRun=null,log=console.log}){
  const deadline=now()+minutes*60;let n=0,limited=0;
  for(;;){
    const t=now();
    try{const r=await run({query,now:t,...(request?{request}:{})});log(JSON.stringify({t,deriv:r}));limited=r?.ok===false&&isRateLimited(r.status)?limited+1:0;}
    catch(e){log(JSON.stringify({t,deriv_error:String(e?.message??"").replace(/[^A-Za-z0-9_ ]/g,"").slice(0,60),...(e?.detail?{detail:e.detail}:{})}));limited=isRateLimited(e?.message)?limited+1:0;}
    if(newsRun&&n%3===0){try{log(JSON.stringify({t,news:await newsRun({query,now:t})}));}catch(e){log(JSON.stringify({t,news_error:String(e?.message??"").replace(/[^A-Za-z0-9_ ]/g,"").slice(0,60)}));}}
    n++;
    await flushUsage(query,"github-deriv",now());
    const next=(Math.floor((now()+backoffSeconds(limited))/300)+1)*300+25; // 25 s after a bar closes so the provider has published it; later after rate limits
    if(next+300>deadline)return n;
    await sleep((next-now())*1000);
  }
}

if(import.meta.url===`file://${process.argv[1]}`){
  const {CF_ACCOUNT_ID,CF_D1_DATABASE_ID,CF_API_TOKEN}=process.env;
  if(!CF_ACCOUNT_ID||!CF_D1_DATABASE_ID||!CF_API_TOKEN){console.error("Missing CF_ACCOUNT_ID, CF_D1_DATABASE_ID or CF_API_TOKEN");process.exit(2);}
  const query=d1Client({accountId:CF_ACCOUNT_ID,databaseId:CF_D1_DATABASE_ID,token:CF_API_TOKEN});
  if(process.env.LOOP_MINUTES){
    const {run:newsRun}=await import("../news-core.mjs");
    const n=await loop({query,minutes:Number(process.env.LOOP_MINUTES),newsRun});
    console.log(JSON.stringify({loop_iterations:n}));
    process.exit(0);
  }
  const result=await run({query});
  console.log(JSON.stringify(result));
  process.exit(result.ok?0:1);
}
