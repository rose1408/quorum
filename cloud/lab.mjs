// Strategy Evolution Lab: authenticated routes and dashboard page for the Cloudflare Worker.
// The Worker only stores, authorises and displays. Research runs in the Python runner (GitHub Actions); uploaded strategy
// text is data and is never executed here. Every route is private and fails closed. Real trading does not exist.
export const LAB_LIMITS={upload:262144,note:200,nonce:64,nonceWindow:300};
// Chunked data uploads. A chunk is <=150000 raw bytes (<=200000 base64 characters) so one D1 row stays far below its 2 MB row limit
// and one request far below the Worker body limit. Pending bytes are capped so uploads can never crowd out the collectors.
export const FILE_LIMITS={chunk:150000,kinds:{CANDLES:{max:8000000,exts:[".csv",".txt"]},TRADES:{max:2000000,exts:[".csv",".txt"]}},
  pendingBytes:40000000,activeUploads:5,perDay:20,staleSeconds:86400,metaBytes:2000,maxOffset:50400};
const TFS={M5:300,M15:900};
const CONVENTIONS=["bid","ask","mid","last","unknown"];
const META_KEYS=["spread","commission","slippage","fillModel","notes","pairedCandlesFileId","chartTimezone","source"];
const LANGS={".pine":"pine",".mq5":"mq5",".mqh":"mq5",".json":"json"};
const MARKETS=["XAUUSD","US30","BTCUSD"];
const TF={M1:60,M5:300,M15:900};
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
  if(b.fixture===true){
    if(!/^FIXTURE_[A-Z0-9]{1,12}$/.test(b.symbol))return "FIXTURE_SYMBOL_REQUIRED";
    if(typeof b.provider!=="string"||!/^FIXTURE_[A-Z0-9_]{3,40}$/.test(b.provider))return "BAD_PROVIDER";
  }else if(!MARKETS.includes(b.symbol))return "UNSUPPORTED_MARKET";
  if(b.timeframe!==undefined&&!Object.prototype.hasOwnProperty.call(TF,b.timeframe))return "BAD_TIMEFRAME";
  if(typeof b.source!=="string"||!b.source.trim())return "EMPTY_SOURCE";
  if(b.source.includes("\u0000")||/[\u0001-\u0008\u000e-\u001f]/.test(b.source))return "BINARY_CONTENT";
  if(new TextEncoder().encode(b.source).length>LAB_LIMITS.upload)return "TOO_LARGE";
  return null;
}

export function validateFileStart(b){
  const kind=FILE_LIMITS.kinds[b.kind];
  if(b.kind==="TICKS")return "TICKS_NOT_UPLOADABLE";   // tick archives are far larger than D1 can hold: use /api/lab/tick-import
  if(!kind)return "UNSUPPORTED_KIND";
  const name=typeof b.filename==="string"?b.filename:"";
  const ext=(name.match(/\.[A-Za-z0-9]+$/)||[""])[0].toLowerCase();
  if(!/^[A-Za-z0-9._ -]{1,80}$/.test(name)||name.includes(".."))return "BAD_FILENAME";
  if(!kind.exts.includes(ext))return "UNSUPPORTED_FILE_TYPE";
  if(!Number.isInteger(b.size)||b.size<1)return "EMPTY_FILE";
  if(b.size>kind.max)return "TOO_LARGE";
  if(typeof b.sha256!=="string"||!/^[0-9a-f]{64}$/.test(b.sha256))return "BAD_SHA256";
  if(b.chunkCount!==Math.ceil(b.size/FILE_LIMITS.chunk))return "BAD_CHUNK_COUNT";
  if(b.fixture===true){if(!/^FIXTURE_[A-Z0-9]{1,12}$/.test(b.symbol))return "FIXTURE_SYMBOL_REQUIRED";}
  else if(!MARKETS.includes(b.symbol))return "UNSUPPORTED_MARKET";
  if(typeof b.provider!=="string"||!/^[A-Z0-9_]{3,32}$/.test(b.provider))return "BAD_PROVIDER";
  if(!Number.isInteger(b.utcOffsetSeconds)||Math.abs(b.utcOffsetSeconds)>FILE_LIMITS.maxOffset)return "TIMEZONE_REQUIRED";
  if(b.kind==="CANDLES"){
    if(!TFS[b.timeframe])return "UNSUPPORTED_TIMEFRAME";
    if(!CONVENTIONS.includes(b.priceConvention))return "PRICE_CONVENTION_REQUIRED";
  }
  const m=b.meta??{};
  if(typeof m!=="object"||Array.isArray(m)||Object.keys(m).some(k=>!META_KEYS.includes(k)||!["string","number"].includes(typeof m[k])))return "BAD_METADATA";
  if(new TextEncoder().encode(JSON.stringify(m)).length>FILE_LIMITS.metaBytes)return "BAD_METADATA";
  return null;
}
const B64=/^[A-Za-z0-9+/]*={0,2}$/;
const b64bytes=s=>{if(typeof s!=="string"||s.length%4||!B64.test(s))return null;try{const bin=atob(s),u=new Uint8Array(bin.length);for(let i=0;i<bin.length;i++)u[i]=bin.charCodeAt(i);return u;}catch{return null;}};
const hexBytes=async u=>[...new Uint8Array(await crypto.subtle.digest("SHA-256",u))].map(b=>b.toString(16).padStart(2,"0")).join("");
const changes=r=>r.meta?.changes??r.changes??0;
async function fileRoute(db,path,b,t){
  if(path==="/api/lab/file/start"){
    const bad=validateFileStart(b);if(bad)return j({error:bad},bad==="TICKS_NOT_UPLOADABLE"?422:422);
    const id=(await hex(["file",b.kind,b.sha256,b.symbol,b.provider,b.timeframe||"",b.utcOffsetSeconds,b.priceConvention||"",b.fixture===true?"F":"R"].join("\u0000"))).slice(0,32);
    const prior=await db.prepare("SELECT status FROM lab_files WHERE file_id=?").bind(id).first();
    if(prior&&prior.status!=="ABORTED")return j({fileId:id,status:"ALREADY_UPLOADED",state:prior.status,chunkSize:FILE_LIMITS.chunk},200);
    const pend=await db.prepare("SELECT COALESCE(SUM(size_bytes),0) AS n, COUNT(*) AS c FROM lab_files WHERE status IN ('UPLOADING','PENDING_VALIDATION','REJECTED')").bind().first();
    if((pend?.n??0)+b.size>FILE_LIMITS.pendingBytes)return j({error:"STORAGE_BUDGET_EXHAUSTED",pendingBytes:pend?.n??0,limit:FILE_LIMITS.pendingBytes},507);
    const act=await db.prepare("SELECT COUNT(*) AS c FROM lab_files WHERE status='UPLOADING'").bind().first();
    if((act?.c??0)>=FILE_LIMITS.activeUploads)return j({error:"TOO_MANY_ACTIVE_UPLOADS"},429);
    const day=await db.prepare("SELECT COUNT(*) AS c FROM lab_files WHERE created_at>?").bind(t-86400).first();
    if((day?.c??0)>=FILE_LIMITS.perDay)return j({error:"DAILY_UPLOAD_LIMIT"},429);
    if(prior){await db.prepare("DELETE FROM lab_files WHERE file_id=? AND status='ABORTED'").bind(id).run();}
    await db.prepare("INSERT INTO lab_files(file_id,kind,filename,size_bytes,sha256,chunk_count,symbol,provider,timeframe_seconds,utc_offset_seconds,price_convention,meta_json,fixture,created_at,uploaded_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
      .bind(id,b.kind,b.filename,b.size,b.sha256,b.chunkCount,b.symbol,b.provider,TFS[b.timeframe]??null,b.utcOffsetSeconds,b.priceConvention??null,JSON.stringify(b.meta??{}),b.fixture===true?1:0,t,"owner").run();
    return j({fileId:id,status:"UPLOADING",chunkSize:FILE_LIMITS.chunk,chunkCount:b.chunkCount},201);
  }
  const fid=typeof b.fileId==="string"&&/^[0-9a-f]{32}$/.test(b.fileId)?b.fileId:null;
  if(!fid)return j({error:"BAD_FILE_ID"},422);
  const f=await db.prepare("SELECT * FROM lab_files WHERE file_id=?").bind(fid).first();
  if(!f)return j({error:"NOT_FOUND"},404);
  if(path==="/api/lab/file/chunk"){
    if(f.status!=="UPLOADING")return j({error:"NOT_UPLOADING",state:f.status},409);
    if(!Number.isInteger(b.n)||b.n<0||b.n>=f.chunk_count)return j({error:"BAD_CHUNK_NUMBER"},422);
    const raw=b64bytes(b.data);if(!raw)return j({error:"BAD_BASE64"},422);
    const want=b.n<f.chunk_count-1?FILE_LIMITS.chunk:f.size_bytes-(f.chunk_count-1)*FILE_LIMITS.chunk;
    if(raw.length!==want)return j({error:"BAD_CHUNK_LENGTH",expected:want},422);
    if(typeof b.sha256!=="string"||await hexBytes(raw)!==b.sha256)return j({error:"CHUNK_HASH_MISMATCH"},422);
    const r=await db.prepare("INSERT OR IGNORE INTO lab_file_chunks(file_id,chunk_no,bytes,sha256,data) VALUES (?,?,?,?,?)").bind(fid,b.n,raw.length,b.sha256,b.data).run();
    if(changes(r)===1)return j({chunk:b.n,status:"STORED"},201);
    const have=await db.prepare("SELECT sha256 FROM lab_file_chunks WHERE file_id=? AND chunk_no=?").bind(fid,b.n).first();
    return have?.sha256===b.sha256?j({chunk:b.n,status:"DUPLICATE"}):j({error:"CHUNK_CONFLICT"},409);
  }
  if(path==="/api/lab/file/finish"){
    if(f.status==="PENDING_VALIDATION")return j({fileId:fid,status:"PENDING_VALIDATION"});
    if(f.status!=="UPLOADING")return j({error:"NOT_UPLOADING",state:f.status},409);
    const s=await db.prepare("SELECT COUNT(*) AS c, COALESCE(SUM(bytes),0) AS n FROM lab_file_chunks WHERE file_id=?").bind(fid).first();
    if(s.c!==f.chunk_count||s.n!==f.size_bytes)return j({error:"INCOMPLETE",received:s.c,expected:f.chunk_count,bytes:s.n},409);
    await db.prepare("UPDATE lab_files SET status='PENDING_VALIDATION',finished_at=? WHERE file_id=? AND status='UPLOADING'").bind(t,fid).run();
    return j({fileId:fid,status:"PENDING_VALIDATION",note:"The runner re-checks the SHA-256 over the whole file, parses it, and records provenance. Nothing is trusted until then."},202);
  }
  if(path==="/api/lab/file/abort"){
    if(f.status!=="UPLOADING")return j({error:"NOT_UPLOADING",state:f.status},409);
    await db.prepare("UPDATE lab_files SET status='ABORTED',reason='aborted by owner',finished_at=? WHERE file_id=?").bind(t,fid).run();
    await db.prepare("DELETE FROM lab_file_chunks WHERE file_id=?").bind(fid).run();
    return j({fileId:fid,status:"ABORTED"});
  }
  return j({error:"NOT_FOUND"},404);
}

// ---- reads (every table may be absent before the first runner start: degrade, never fail) --------------------------------
// Email Notifications section. Only sanitized, fixed-vocabulary text reaches the page: no hosts, addresses or secrets exist in D1,
// and any error text outside a conservative pattern is replaced by a generic label.
const safeErr=e=>e==null||e===""?null:(/^[A-Za-z0-9_ .:-]{1,60}$/.test(String(e))?String(e):"DELIVERY_ERROR");
export function emailSection(statusJson,rows,now){
  let st=null;try{st=statusJson?JSON.parse(statusJson):null;}catch{st=null;}
  const list=(rows??[]).map(r=>({kind:r.kind,test:r.kind==="TEST_NOTIFICATION",status:r.status,attempts:r.attempts,createdAt:r.created_at,deliveredAt:r.delivered_at??null,error:safeErr(r.last_error)}));
  const lastDelivered=list.find(r=>r.status==="DELIVERED")??null,lastTest=list.find(r=>r.test)??null,lastError=list.find(r=>r.error)??null;
  const checkedAt=st&&Number.isInteger(st.checked_at)?st.checked_at:null;
  const configured=st?st.enabled===true:null;
  return {configured,configuredNote:configured===null?"Not reported yet: the runner has not checked delivery settings.":configured?"Email delivery is configured (secrets present in the runner).":"Email delivery is NOT configured: add the GitHub Actions secrets listed in docs/EMAIL_NOTIFICATIONS.md.",
    checkedAt,stale:checkedAt!==null&&now-checkedAt>3*3600,lastDelivered,lastTest,lastError:lastError?{at:lastError.createdAt,error:lastError.error,status:lastError.status}:null,recent:list};
}
// Job totals without a full-table aggregate on every build: the live statuses use the (status, lease_until) index, and the lifetime DONE
// total (which only grows) is cached for DONE_TTL seconds against the stable raw database handle. Only the DONE figure can be that stale.
const DONE_TTL=600,DONE_MEMO=new WeakMap(),rawKey=db=>db?.[Symbol.for("quorum.rawdb")]??db;
// A database read that FAILED must never look like an empty result. This reader returns [] for a table that does not exist yet (a legitimately empty,
// not-yet-created table) but records any other failure in `failed`, keyed by table, so every consumer can say "unavailable" instead of "0".
const tableOf=sql=>{let t=String(sql),p;do{p=t;t=t.replace(/\([^()]*\)/g,"");}while(t!==p);   // drop (sub)queries: the statement's own table is its top-level FROM
  return (/\bFROM\s+([A-Za-z_][A-Za-z0-9_]*)/i.exec(t)||[])[1]||"unknown";};
export function trackedReader(db){
  const failed=new Set();
  const all=async(sql,p=[])=>{
    try{return (await db.prepare(sql).bind(...p).all()).results??[];}
    catch(e){if(!/no such table/i.test(String(e&&e.message||e)))failed.add(tableOf(sql));return [];}
  };
  all.failed=failed;return all;
}
export async function jobStatusCounts(db,now,all){
  const bad=()=>all.failed&&all.failed.has("lab_jobs");
  const live=await all("SELECT status,COUNT(*) AS n FROM lab_jobs WHERE status IN ('PENDING','RUNNING','DEAD') GROUP BY status");
  if(bad())return null;                                                         // unavailable, not zero
  const k=rawKey(db);let m=typeof k==="object"&&k?DONE_MEMO.get(k):null;
  if(!(m&&now-m.at<DONE_TTL)){
    const d=await all("SELECT COUNT(*) AS n FROM lab_jobs WHERE status='DONE'");
    if(bad())return null;                                                       // a failed count is never memoised as 0
    m={at:now,n:d[0]?.n??0};if(typeof k==="object"&&k)DONE_MEMO.set(k,m);
  }
  return m.n?[...live,{status:"DONE",n:m.n}]:live;
}
// Latest data-quality report of EVERY enabled dataset (one primary-key seek each). The previous query took only reports in the single newest
// bucket, which silently dropped any dataset whose latest report sits in an earlier bucket and scanned the whole table on every call.
export async function latestQuality(db,all){
  const keys=await all("SELECT symbol||':'||provider||':'||timeframe_seconds AS k FROM quorum_markets WHERE enabled=1 ORDER BY 1");
  if(!keys.length)return all("SELECT dataset_key,bucket,report_json FROM lab_quality_reports WHERE bucket=(SELECT MAX(bucket) FROM lab_quality_reports) ORDER BY dataset_key");
  const rows=await Promise.all(keys.map(x=>all("SELECT dataset_key,bucket,report_json FROM lab_quality_reports WHERE dataset_key=? ORDER BY bucket DESC LIMIT 1",[x.k])));
  return rows.flat();
}
// Health of the research runner. In scheduled drain mode (one durable row per invocation in lab_runner_runs) a heartbeat age alone cannot say whether the
// runner is healthy, so the state is derived from the last run's outcome, how long ago the schedule last fired relative to its own interval, and backlog age.
// A silent schedule (workflow disabled, Actions allowance exhausted, GitHub outage) is never "healthy": after 3 intervals it is EXTERNALLY_BLOCKED.
export const RUNNER_STATES={
  HEALTHY_WAITING:["Healthy, waiting for the next scheduled run","green"],ACTIVELY_PROCESSING:["Processing now","green"],DELAYED_SCHEDULE:["Scheduled run is late","amber"],
  INTERRUPTED:["Last run was interrupted","red"],BUDGET_EXHAUSTED:["Budget exhausted (waiting for the reset)","amber"],GOVERNANCE_UNAVAILABLE:["Governance unavailable: protected research stopped","red"],
  PRIVATE_UNAVAILABLE:["Private package unavailable: research not started","red"],EXTERNALLY_BLOCKED:["No scheduled run seen: workflow disabled, allowance exhausted or GitHub outage","red"],
  NEEDS_OWNER_ATTENTION:["Needs owner attention","red"],NEVER_STARTED:["Never started","grey"],CONTINUOUS:["Continuous runner","green"],CONTINUOUS_STALE:["Continuous runner not reporting","red"]};
export function runnerHealth(runs,backlog,worker,now){
  const list=(runs||[]).filter(r=>r.stop_reason!=="ALREADY_RUNNING");
  if(!list.length){
    const hb=worker?.heartbeat_at??null;
    if(hb===null)return {state:"NEVER_STARTED",healthy:false};
    const ok=now-hb<900&&worker.status!=="STOPPED";
    return {state:ok?"CONTINUOUS":"CONTINUOUS_STALE",healthy:ok};
  }
  const r=list[0],interval=r.interval_s||7200,age=now-r.started_at,detail={lastStartedAt:r.started_at,intervalSeconds:interval,nextExpectedAt:r.started_at+interval,lastStop:r.stop_reason??null,lastDurationSeconds:r.duration_s??null,billedMinutesEstimate:r.billed_minutes_est??null,backlogJobs:backlog?.n??0,oldestPendingAgeSeconds:backlog?.oldestAge??0};
  const out=(state,healthy)=>({state,healthy,...detail});
  if(r.status==="RUNNING"){
    const alive=now-r.heartbeat_at<=1200&&now-r.started_at<=(r.max_seconds||2700)+900;
    return out(alive?"ACTIVELY_PROCESSING":"INTERRUPTED",alive);
  }
  if(r.status==="INTERRUPTED")return out("INTERRUPTED",false);
  if(r.stop_reason==="PRIVATE_UNAVAILABLE")return out("PRIVATE_UNAVAILABLE",false);
  if(r.stop_reason==="GOVERNANCE_UNAVAILABLE")return out("GOVERNANCE_UNAVAILABLE",false);
  if(r.stop_reason==="BUDGET_D1"||r.stop_reason==="MONTHLY_MINUTE_CAP")return out("BUDGET_EXHAUSTED",false);
  if(age>3*interval)return out("EXTERNALLY_BLOCKED",false);
  if(age>1.5*interval)return out("DELAYED_SCHEDULE",false);
  const stuck=(backlog?.oldestAge??0)>3*interval,failing=list.slice(0,3).length===3&&list.slice(0,3).every(x=>(x.jobs_failed||0)>0&&(x.jobs_done||0)===0);
  if(stuck||failing)return out("NEEDS_OWNER_ATTENTION",false);
  return out("HEALTHY_WAITING",true);
}
export async function overview(db,now,budget){
  const all=trackedReader(db);
  const idRows=await all("SELECT i.artifact_id,i.engine,i.relation,i.lineage_root,i.linked_to,i.fp_version  FROM rl_identity i ORDER BY i.seq DESC LIMIT 100");
  const runRows=await all("SELECT run_id,started_at,heartbeat_at,ended_at,status,stop_reason,interval_s,max_seconds,jobs_done,jobs_failed,duration_s,billed_minutes_est FROM lab_runner_runs ORDER BY started_at DESC LIMIT 6");
  const bl=runRows.length?(await all("SELECT COUNT(*) AS n,MIN(created_at) AS o FROM lab_jobs WHERE status='PENDING'"))[0]:null;
  const [jobs,uploads,strategies,states,rejections,experiments,watches,outbox,datasets,quality,runner,control,mails]=await Promise.all([
    jobStatusCounts(db,now,all),
    all("SELECT upload_id,filename,language,symbol,status,reason,artifact_id,uploaded_at FROM lab_uploads ORDER BY uploaded_at DESC LIMIT 30"),
    all("SELECT artifact_id,root_id,parent_id,filename,symbol,provider,timeframe_seconds,source_sha256,uploaded_at FROM lab_strategies ORDER BY uploaded_at DESC LIMIT 50"),
    all("SELECT s.artifact_id,s.state,s.at,s.evidence FROM rl_states s JOIN (SELECT artifact_id,MAX(seq) AS m FROM rl_states GROUP BY artifact_id) x ON x.m=s.seq ORDER BY s.at DESC LIMIT 100"),
    all("SELECT artifact_id,reason,at,detail FROM rl_rejections ORDER BY seq DESC LIMIT 30"),
    all("SELECT artifact_id,kind,outcome,at,detail FROM rl_experiments ORDER BY seq DESC LIMIT 30"),
    all("SELECT w.artifact_id,w.symbol,w.state,w.reason,w.frozen_at,w.last_ts,w.last_issue,(SELECT COUNT(*) FROM pp_trades t WHERE t.artifact_id=w.artifact_id) AS trades FROM pp_watch w ORDER BY w.updated DESC LIMIT 30"),
    all("SELECT status,COUNT(*) AS n FROM lab_outbox GROUP BY status"),
    all("SELECT dataset_id,symbol,provider,timeframe_seconds,bars,first_ts,last_ts,raw_sha256,imported_at FROM lab_datasets ORDER BY imported_at DESC LIMIT 20"),
    latestQuality(db,all),
    all("SELECT status,heartbeat_at FROM quorum_workers WHERE worker_id='lab-runner'"),
    all("SELECT k,v FROM lab_control WHERE k IN ('research_paused','email_status')"),
    all("SELECT kind,status,attempts,created_at,delivered_at,last_error FROM lab_outbox ORDER BY created_at DESC LIMIT 6")]);
  const parse=s=>{try{return JSON.parse(s);}catch{return null;}};
  const bad=t=>all.failed.has(t);
  const runnerUnavailable=bad("quorum_workers")||bad("lab_runner_runs")||bad("lab_jobs");     // runner health is never derived from reads that failed
  const eligibilityUnavailable=bad("pp_watch")||bad("rl_states");                              // nor is eligibility
  const hb=runner[0]?.heartbeat_at??null;
  // The research ledger is append-only, so a withdrawn candidate keeps its REVIEW_ELIGIBLE row. Every display state therefore takes the watch's current
  // state into account: a candidate whose eligibility was withdrawn (or halted) must never be counted as demo-eligible.
  const watchState=Object.fromEntries(watches.map(w=>[w.artifact_id,w.state]));
  const effective=(id,st)=>st==="REVIEW_ELIGIBLE"&&eligibilityUnavailable?"ELIGIBILITY_UNVERIFIED":st==="REVIEW_ELIGIBLE"&&(watchState[id]==="SUSPENDED"||watchState[id]==="HALTED")?"ELIGIBILITY_WITHDRAWN":st;
  const idById=Object.fromEntries(idRows.map(r=>[r.artifact_id,{engine:r.engine,relation:r.relation,root:r.lineage_root,linkedTo:r.linked_to,fp:r.fp_version,members:idRows.filter(x=>x.lineage_root===r.lineage_root).length}]));
  const stateById=Object.fromEntries(states.map(s=>[s.artifact_id,effective(s.artifact_id,s.state)]));
  return {asOf:now,orders:"DISABLED",research:"ADVISORY_ONLY",
    unavailable:[...all.failed].sort(),
    eligibility:eligibilityUnavailable?{status:"UNAVAILABLE",note:"Eligibility could not be read; no candidate is shown as eligible."}:{status:"AVAILABLE"},
    runner:runnerUnavailable?{status:"UNAVAILABLE",heartbeatAt:null,ageSeconds:null,healthy:null,classification:"DATA_UNAVAILABLE",label:"Runner status unavailable (a database read failed)",detail:null,recentRuns:[]}:(()=>{const h=runnerHealth(runRows,bl?{n:bl.n,oldestAge:bl.o?now-bl.o:0}:null,runner[0],now);return {status:runner[0]?.status??"NEVER_STARTED",heartbeatAt:hb,ageSeconds:hb?now-hb:null,healthy:h.healthy,classification:h.state,label:(RUNNER_STATES[h.state]||[h.state])[0],detail:h,recentRuns:runRows.slice(0,3).map(x=>({startedAt:x.started_at,stop:x.stop_reason,status:x.status,done:x.jobs_done,failed:x.jobs_failed,minutes:x.billed_minutes_est}))};})(),
    paused:control.find(c=>c.k==='research_paused')?.v==="1",email:emailSection(control.find(c=>c.k==='email_status')?.v,mails,now),jobs:jobs===null?null:Object.fromEntries(jobs.map(x=>[x.status,x.n])),
    uploads,strategies:strategies.map(s=>({...s,state:stateById[s.artifact_id]??"DRAFT",lineage:idById[s.artifact_id]??null})),
    stages:states.map(s=>({artifactId:s.artifact_id,state:effective(s.artifact_id,s.state),ledgerState:s.state,at:s.at,evidence:parse(s.evidence)})),
    rejected:rejections.map(r=>({...r,detail:parse(r.detail)})),experiments:experiments.map(r=>({...r,detail:parse(r.detail)})),
    paper:watches.map(w=>({...w,demoEligible:!eligibilityUnavailable&&w.state==="REVIEW_ELIGIBLE",note:w.state==="REVIEW_ELIGIBLE"?"Eligible for HUMAN review of a supervised demo test; not a trade instruction.":(w.state==="SUSPENDED"?"Eligibility withdrawn: the evidence deteriorated. Not eligible; a changed strategy is a new version.":null)})),
    outbox:bad("lab_outbox")?null:Object.fromEntries(outbox.map(x=>[x.status,x.n])),datasets,quality:quality.map(q=>({key:q.dataset_key,bucket:q.bucket,report:parse(q.report_json)})),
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
// Delivery-time eligibility. A DEMO_REVIEW_ELIGIBLE notice is re-checked against CURRENT eligibility immediately before it is handed to the consumer.
// A candidate that was suspended, halted, retired or rejected since the notice was queued gets its notice WITHDRAWN (row and attempt history kept) and it is never returned.
// If eligibility cannot be read the call throws (the route answers 503): nothing is delivered on a guess, and the notices stay PENDING.
export async function currentEligibility(db,artifactId){
  const w=await db.prepare("SELECT state FROM pp_watch WHERE artifact_id=?").bind(artifactId).first();
  const st=await db.prepare("SELECT state FROM rl_states WHERE artifact_id=? ORDER BY seq DESC LIMIT 1").bind(artifactId).first();
  if(!w)return {ok:false,why:"NO_WATCH"};
  if(w.state!=="REVIEW_ELIGIBLE")return {ok:false,why:"WATCH_"+w.state};
  if(!st||st.state!=="REVIEW_ELIGIBLE")return {ok:false,why:"LEDGER_"+(st?st.state:"NO_STATE")};
  return {ok:true,why:"ELIGIBLE"};
}
export async function outboxDue(db,now,limit=20){
  const rows=(await db.prepare("SELECT outbox_id,kind,payload_json,attempts,created_at FROM lab_outbox WHERE status='PENDING' AND next_attempt_at<=? ORDER BY created_at LIMIT ?").bind(now,limit).all()).results??[];
  const out=[];
  for(const r of rows){
    if(r.kind!=="DEMO_REVIEW_ELIGIBLE"){out.push(r);continue;}
    let aid=null;try{aid=JSON.parse(r.payload_json).artifact_id||null;}catch{}
    const e=aid?await currentEligibility(db,aid):{ok:false,why:"NO_ARTIFACT"};
    if(e.ok){out.push(r);continue;}
    const n=r.attempts+1;
    await db.prepare("INSERT OR IGNORE INTO lab_outbox_attempts VALUES (?,?,?,?,?)").bind(r.outbox_id,n,now,"WITHDRAWN_BEFORE_DELIVERY",e.why).run();
    await db.prepare("UPDATE lab_outbox SET status='WITHDRAWN',attempts=?,last_error=? WHERE outbox_id=? AND status='PENDING'").bind(n,"ELIGIBILITY_"+e.why,r.outbox_id).run();
  }
  return out;
}
export async function outboxAck(db,id,outcome,now,note=""){
  const row=await db.prepare("SELECT status,attempts FROM lab_outbox WHERE outbox_id=?").bind(id).first();
  if(!row)return "UNKNOWN";
  if(row.status==="DELIVERED"||row.status==="DEAD"||row.status==="WITHDRAWN")return row.status;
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
const OVERVIEW={v:null,at:0},OVERVIEW_TTL=60;
export const resetOverviewCache=()=>{OVERVIEW.v=null;OVERVIEW.at=0;};
export async function labRoute(request,env,ctx,{authorizeOwner,authorizeAutomation=async()=>false,budget=async()=>null,now=()=>Math.floor(Date.now()/1000)}){
  const url=new URL(request.url),path=url.pathname;
  if(path!=="/lab"&&!path.startsWith("/api/lab/"))return null;
  const db=env.RESEARCH_DB,t=now();
  if(request.method!=="GET")resetOverviewCache();   // any write (test notification, upload, pause) shows up immediately
  const automationPaths=path==="/api/lab/outbox/pending"||path==="/api/lab/outbox/ack"||path==="/api/lab/report/daily";
  const ok=(await authorizeOwner(request,env,ctx))||(automationPaths&&await authorizeAutomation(request,env,ctx));
  if(!ok)return j({error:"OWNER_AUTH_REQUIRED"},403);
  if(path==="/lab"&&request.method==="GET")return new Response(LAB_PAGE,{headers:{...H,"Content-Type":"text/html; charset=utf-8",
    "Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"}});
  try{
    if(request.method==="GET"){
      if(path==="/api/lab/overview"){            // short server-side memo: several open tabs cost one set of D1 reads per minute
        if(OVERVIEW.v&&t-OVERVIEW.at<OVERVIEW_TTL&&url.searchParams.get("fresh")!=="1")return j(OVERVIEW.v);
        const v=await overview(db,t,await budget());if(!v.unavailable.length){OVERVIEW.v=v;OVERVIEW.at=t;}return j(v);   // a degraded view is shown, flagged, and never cached
      }
      if(path==="/api/lab/strategy"||path==="/api/lab/export"){
        const d=await strategyDetail(db,url.searchParams.get("id")||"");if(!d)return j({error:"NOT_FOUND"},404);
        if(path==="/api/lab/strategy")return j(d);
        const text=exportText(d);if(!text)return j({error:"NO_SOURCE"},404);
        return new Response(text,{headers:{...H,"Content-Type":"text/plain; charset=utf-8","Content-Disposition":"attachment; filename=\"quorum-"+d.artifactId.slice(0,12)+".pine\""}});
      }
      if(path==="/api/lab/files"){
        const rows=(await safe(()=>db.prepare("SELECT f.file_id,f.kind,f.filename,f.size_bytes,f.chunk_count,f.symbol,f.provider,f.timeframe_seconds,f.price_convention,f.status,f.reason,f.dataset_id,f.fixture,f.created_at,(SELECT COUNT(*) FROM lab_file_chunks c WHERE c.file_id=f.file_id) AS chunks_received FROM lab_files f ORDER BY f.created_at DESC LIMIT 30").bind().all(),{results:[]})).results??[];
        return j({files:rows,limits:{chunk:FILE_LIMITS.chunk,pendingBytes:FILE_LIMITS.pendingBytes,kinds:FILE_LIMITS.kinds},asOf:t});
      }
      if(path==="/api/lab/outbox/pending"){
        try{return j({items:await outboxDue(db,t),asOf:t});}
        catch{return j({error:"ELIGIBILITY_UNAVAILABLE",items:[]},503);}      // fail closed: nothing is delivered when current eligibility cannot be read
      }
      if(path==="/api/lab/report/daily")return j(await dailyReport(db,t));
      return j({error:"NOT_FOUND"},404);
    }
    if(request.method!=="POST")return j({error:"METHOD_NOT_ALLOWED"},405);
    // Writes: same-origin browser calls only (owner), or the authenticated automation for outbox acknowledgements.
    const isAck=path==="/api/lab/outbox/ack";
    if(!isAck&&!sameOrigin(request))return j({error:"CROSS_ORIGIN_REFUSED"},403);
    const isFile=path.startsWith("/api/lab/file/");
    const body=await readJson(request,path==="/api/lab/upload"?LAB_LIMITS.upload+4096:path==="/api/lab/file/chunk"?Math.ceil(FILE_LIMITS.chunk*4/3)+1024:isFile?8192:4096);
    if(body.error)return j({error:body.error},body.status);
    const b=body.value;
    if(!isAck&&!await consumeNonce(db,request.headers.get("X-Quorum-Nonce"),t))return j({error:"REPLAY_OR_MISSING_NONCE"},409);
    if(isFile)return await fileRoute(db,path,b,t);
    if(path==="/api/lab/upload"){
      const bad=validateUpload(b);if(bad)return j({error:bad},422);
      const tfName=b.timeframe===undefined?"M5":b.timeframe;   // M5 stays the default so existing upload ids are unchanged
      const id=await hex(tfName==="M5"?["pine",b.symbol,b.source].join("\u0000"):["pine",b.symbol,b.source,tfName].join("\u0000")),language=LANGS[(b.filename.match(/\.[A-Za-z0-9]+$/)[0]).toLowerCase()];
      const r=await db.prepare("INSERT OR IGNORE INTO lab_uploads(upload_id,filename,language,source_text,symbol,provider,timeframe_seconds,uploaded_at,uploaded_by) VALUES (?,?,?,?,?,?,?,?,?)")
        .bind(id,b.filename,language,b.source,b.symbol,b.fixture===true?b.provider:"BIQUOTE_AGGREGATE",TF[tfName],t,"owner").run();
      const fresh=(r.meta?.changes??r.changes??0)===1;
      return j({uploadId:id,status:fresh?"PENDING_VALIDATION":"ALREADY_UPLOADED",note:"Validation and research run in the cloud runner; the original is preserved unmodified."},fresh?201:200);
    }
    if(path==="/api/lab/control"){
      if(b.action!=="pause"&&b.action!=="resume")return j({error:"BAD_ACTION"},422);
      await db.prepare("INSERT INTO lab_control(k,v,updated_at,updated_by) VALUES ('research_paused',?,?,'owner') ON CONFLICT(k) DO UPDATE SET v=excluded.v,updated_at=excluded.updated_at,updated_by=excluded.updated_by").bind(b.action==="pause"?"1":"0",t).run();
      return j({paused:b.action==="pause"});
    }
    if(path==="/api/lab/outbox/test"){
      const key=await hex("test|"+t+"|"+(request.headers.get("X-Quorum-Nonce")||"")),payload=JSON.stringify({kind:"TEST_NOTIFICATION",message:"TEST NOTIFICATION - NOT A STRATEGY DISCOVERY. Quorum email delivery check only. No strategy, result or action is implied. Orders are disabled.",orders_enabled:false});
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
<div class="p"><h2>Upload a strategy</h2><div class="row"><input id="fn" placeholder="file name, e.g. my_rule.pine" size="28"><select id="sym"><option>XAUUSD</option><option>US30</option><option>BTCUSD</option></select><select id="utf" title="Timeframe the strategy is meant for"><option value="M5">M5</option><option value="M15">M15</option><option value="M1">M1</option></select><button id="up">Upload</button><button id="pause">Pause research</button><button id="resume">Resume research</button></div><textarea id="src" placeholder="Paste Pine v5 source (max 256 KB). Only the safe Pine subset is interpreted; anything else is rejected with a reason. Uploaded code is never executed."></textarea><div id="msg" class="m"></div></div>
<div class="p"><h2>Upload candle data or a TradingView trade list</h2><p class="m">Large files are sent in small verified pieces. The timezone and price convention are required and never guessed. Tick archives are imported by the runner, not uploaded here.</p><div class="row"><select id="fk"><option>CANDLES</option><option>TRADES</option></select><select id="fs"><option>XAUUSD</option><option>US30</option><option>BTCUSD</option></select><input id="fp" placeholder="provider label, e.g. MT5_EXPORT" size="24"><select id="ft"><option>M5</option><option>M15</option></select><input id="fo" placeholder="UTC offset seconds of the file clock" size="22"><select id="fc"><option>bid</option><option>ask</option><option>mid</option><option>last</option><option>unknown</option></select></div><div class="row"><input type="file" id="ff" accept=".csv,.txt"><button id="fgo">Upload file</button><progress id="fprog" value="0" max="1" style="width:200px"></progress></div><div id="fmsg" class="m" role="status"></div><div id="files"></div></div>
<div class="p" id="email"><h2>Email Notifications</h2><div id="emailstat" class="m">Loading…</div>
<div class="row"><button id="test">Send test notification</button></div>
<p class="m" id="emsg"></p><p class="m">A test is clearly labelled "TEST" in its subject and body and is never a strategy discovery. It is queued and sent by the research runner within about an hour (when email delivery is configured), and counts as delivered only when you actually receive it. Credentials are never shown here.</p></div>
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
  $("strat").innerHTML=tbl(["Strategy","Market","Stage","Lineage","Original SHA-256","Uploaded",""],d.strategies.map(s=>[esc(s.filename),esc(s.symbol),esc(s.state),esc(s.lineage?(s.lineage.relation==="SEMANTIC_MATCH"?"Matches earlier hypothesis (shared lineage; similarity, not proof of equivalence)":"Own lineage")+" · "+s.lineage.members+" in lineage":"Not registered (earlier record)"),esc(s.source_sha256.slice(0,12)),when(s.uploaded_at),'<a href="/api/lab/export?id='+s.artifact_id+'">verified export</a> · <a href="/api/lab/strategy?id='+s.artifact_id+'">versions</a>']));
  $("uploads").innerHTML=tbl(["File","Market","Status","Reason","When"],d.uploads.map(u=>[esc(u.filename),esc(u.symbol),esc(u.status),esc(u.reason||""),when(u.uploaded_at)]));
  $("paper").innerHTML=tbl(["Strategy","State","Post-freeze trades","Frozen","Note"],d.paper.map(w=>[esc(w.artifact_id.slice(0,12)),esc(w.state+(w.reason?" ("+w.reason+")":"")),w.trades,when(w.frozen_at),esc(w.note||w.last_issue||"")]))+'<p class="m">'+esc(d.meaning.prospectiveDemoEligibility)+"</p>";
  $("rej").innerHTML=tbl(["Strategy","Reason","When"],d.rejected.map(x=>[esc(x.artifact_id.slice(0,12)),esc(x.reason),when(x.at)]));
  $("exp").innerHTML=tbl(["Strategy","Kind","Outcome","When"],d.experiments.map(x=>[esc(x.artifact_id.slice(0,12)),esc(x.kind),esc(x.outcome),when(x.at)]));
  $("data").innerHTML=tbl(["Dataset","Market","Bars","Range","SHA-256 (upload)"],d.datasets.map(x=>[esc(x.dataset_id.slice(0,12)),esc(x.symbol),x.bars,when(x.first_ts)+" → "+when(x.last_ts),esc((x.raw_sha256||"").slice(0,12))]))+tbl(["Live data","Bars","Gaps","Unresolved defects","Qualified from","Verdict","Age (s)"],d.quality.map(q=>[esc(q.key),q.report?.bars,q.report?.gap_total??q.report?.gap_count,q.report?.unresolved_total??"",q.report?.qualified_from?when(q.report.qualified_from):"",esc((q.report?.verdict||"")+(q.report?.reason?" ("+q.report.reason+")":"")),q.report?.age_seconds]));
  const e=d.email,mk=r=>r?(r.test?"TEST ":"")+esc(r.status)+" at "+when(r.deliveredAt||r.createdAt):"none yet";
  $("emailstat").innerHTML='Configuration: <b class="'+(e.configured?"ok":e.configured===false?"bad":"w")+'">'+(e.configured===null?"UNKNOWN":e.configured?"CONFIGURED":"NOT CONFIGURED")+"</b> — "+esc(e.configuredNote)+(e.checkedAt?" (checked "+when(e.checkedAt)+(e.stale?", STALE":"")+")":"")+"<br>Last test: "+mk(e.lastTest)+"<br>Last delivery: "+mk(e.lastDelivered)+"<br>Last error: "+(e.lastError?esc(e.lastError.error)+" ("+esc(e.lastError.status)+", "+when(e.lastError.at)+")":"none")+
    tbl(["Kind","Status","Attempts","Created"],e.recent.map(r=>[esc(r.kind),esc(r.status),r.attempts,when(r.createdAt)]));
  const b=d.budget;$("ops").innerHTML="Jobs: "+esc(JSON.stringify(d.jobs))+"<br>Notifications: "+esc(JSON.stringify(d.outbox))+"<br>D1 read budget: "+(b?esc(b.level)+" — "+b.rowsRead+" rows read today ("+esc(JSON.stringify(b.bySource))+"). "+esc(b.coverage||""):"unavailable");
}
$("up").onclick=async()=>{const r=await post("/api/lab/upload",{filename:$("fn").value,symbol:$("sym").value,timeframe:$("utf").value,source:$("src").value});$("msg").textContent=r.s<300?"Accepted for validation: "+r.b.status:"Refused: "+(r.b.error||r.s);load();};
$("pause").onclick=async()=>{await post("/api/lab/control",{action:"pause"});load();};$("resume").onclick=async()=>{await post("/api/lab/control",{action:"resume"});load();};
$("test").onclick=async()=>{const r=await post("/api/lab/outbox/test",{});$("emsg").textContent=r.s<300?"TEST notification queued. It counts as delivered only once you actually receive it.":"Refused: "+(r.b.error||r.s);load();};

const hexOf=async u=>[...new Uint8Array(await crypto.subtle.digest("SHA-256",u))].map(b=>b.toString(16).padStart(2,"0")).join("");
const b64=u=>{let s="";for(let i=0;i<u.length;i+=8192)s+=String.fromCharCode.apply(null,u.subarray(i,i+8192));return btoa(s);};
async function sendFile(){
  const f=$("ff").files[0],say=m=>$("fmsg").textContent=m;
  if(!f){say("Choose a file first.");return;}
  const off=Number($("fo").value);if($("fo").value.trim()===""||!Number.isInteger(off)){say("Enter the file clock's UTC offset in seconds (0 for UTC). It is required.");return;}
  const buf=new Uint8Array(await f.arrayBuffer()),CH=150000,count=Math.ceil(buf.length/CH),kind=$("fk").value;
  const st=await post("/api/lab/file/start",{kind:kind,filename:f.name,size:buf.length,sha256:await hexOf(buf),chunkCount:count,symbol:$("fs").value,provider:$("fp").value.trim().toUpperCase(),
    timeframe:kind==="CANDLES"?$("ft").value:undefined,utcOffsetSeconds:off,priceConvention:kind==="CANDLES"?$("fc").value:undefined});
  if(st.s>=300){say("Refused: "+(st.b.error||st.s));return;}
  if(st.b.status==="ALREADY_UPLOADED"){say("Already uploaded ("+st.b.state+").");load();return;}
  $("fprog").max=count;$("fprog").value=0;
  for(let n=0;n<count;n++){
    const part=buf.subarray(n*CH,Math.min(buf.length,(n+1)*CH));let ok=false,last="";
    for(let a=0;a<4&&!ok;a++){const r=await post("/api/lab/file/chunk",{fileId:st.b.fileId,n:n,sha256:await hexOf(part),data:b64(part)});ok=r.s<300;last=r.b.error||r.s;if(!ok)await new Promise(res=>setTimeout(res,500*(a+1)));}
    if(!ok){say("Stopped at piece "+(n+1)+" of "+count+": "+last+". Re-select the same file and upload again; finished pieces are kept.");return;}
    $("fprog").value=n+1;say("Sent "+(n+1)+" of "+count+" pieces");
  }
  const fin=await post("/api/lab/file/finish",{fileId:st.b.fileId});
  say(fin.s<300?"Uploaded. The runner will verify, parse and qualify it; the result appears below.":"Not finished: "+(fin.b.error||fin.s));load();
}
$("fgo").onclick=sendFile;
async function loadFiles(){const r=await fetch("/api/lab/files");if(!r.ok)return;const d=await r.json();
  $("files").innerHTML=tbl(["File","Kind","Market","Provider","Pieces","Status","Reason"],d.files.map(x=>[esc(x.filename),esc(x.kind+(x.fixture?" (FIXTURE)":"")),esc(x.symbol),esc(x.provider),x.chunks_received+"/"+x.chunk_count,esc(x.status),esc(x.reason||"")]));}
// Poll politely: every 5 minutes, never while the tab is hidden, and once on return to the tab (each refresh costs about a dozen D1 queries).
let lastPoll=Date.now();
function poll(){if(document.hidden)return;lastPoll=Date.now();load();loadFiles();}
load();loadFiles();setInterval(()=>{if(Date.now()-lastPoll>=290000)poll();},30000);
document.addEventListener("visibilitychange",()=>{if(!document.hidden&&Date.now()-lastPoll>=60000)poll();});
</script></main></body></html>`;
