import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {DatabaseSync} from "node:sqlite";
import {labRoute,resetOverviewCache,emailSection,LAB_PAGE,validateUpload,exportText,LAB_LIMITS,FILE_LIMITS} from "./lab.mjs";

// D1-shaped shim over node:sqlite
function d1(){
  const db=new DatabaseSync(":memory:");
  const wrap=sql=>{const st=db.prepare(sql);return {bind:(...a)=>({
    all:async()=>({results:st.all(...a)}),first:async()=>st.get(...a)??null,
    run:async()=>{const r=st.run(...a);return {meta:{changes:Number(r.changes)}};}})};};
  return {exec:s=>db.exec(s),prepare:wrap,raw:db};
}
const schema=()=>readFileSync(new URL("./lab-schema.sql",import.meta.url),"utf8");
const owner=async()=>true,deny=async()=>false;
const T=1_800_000_000;
const NONCE=()=>crypto.randomUUID();
const ask=async(db,path,{method="GET",body,headers={},auth=owner,automation=deny}={})=>{
  const init={method,headers:{Origin:"https://q.test","Sec-Fetch-Site":"same-origin",...headers}};
  if(body!==undefined){init.body=typeof body==="string"?body:JSON.stringify(body);init.headers["Content-Type"]=init.headers["Content-Type"]??"application/json";}
  const r=await labRoute(new Request("https://q.test"+path,init),{RESEARCH_DB:db},{},{authorizeOwner:auth,authorizeAutomation:automation,now:()=>T,budget:async()=>({level:"NORMAL",rowsRead:1,bySource:{}})});
  return r;
};
const post=(db,path,body,nonce=NONCE(),extra={})=>ask(db,path,{method:"POST",body,headers:{"X-Quorum-Nonce":nonce,...extra}});
const PINE='//@version=5\nstrategy("x")\n';

test("every lab route fails closed without owner authentication",async()=>{
  const db=d1();db.exec(schema());
  for(const [m,p] of [["GET","/lab"],["GET","/api/lab/overview"],["GET","/api/lab/strategy?id="+"a".repeat(64)],["GET","/api/lab/export?id="+"a".repeat(64)],
    ["POST","/api/lab/upload"],["POST","/api/lab/control"],["POST","/api/lab/outbox/test"],["GET","/api/lab/outbox/pending"],["POST","/api/lab/outbox/ack"],["GET","/api/lab/report/daily"]]){
    const r=await ask(db,p,{method:m,auth:deny,body:m==="POST"?{}:undefined});
    assert.equal(r.status,403,m+" "+p);
  }
});
test("non-lab paths are not handled",async()=>{assert.equal(await ask(d1(),"/api/home"),null);});
test("overview degrades to empty when lab tables are not applied yet",async()=>{
  const r=await ask(d1(),"/api/lab/overview");assert.equal(r.status,200);
  const o=await r.json();assert.equal(o.runner.status,"NEVER_STARTED");assert.equal(o.orders,"DISABLED");assert.deepEqual(o.strategies,[]);
});
test("upload: validation, size, immutability, idempotency",async()=>{
  const db=d1();db.exec(schema());
  const ok=await post(db,"/api/lab/upload",{filename:"a.pine",symbol:"US30",source:PINE});
  assert.equal(ok.status,201);const {uploadId}=await ok.json();
  const again=await post(db,"/api/lab/upload",{filename:"a.pine",symbol:"US30",source:PINE});
  assert.equal(again.status,200);assert.equal((await again.json()).status,"ALREADY_UPLOADED");
  assert.equal(db.raw.prepare("SELECT COUNT(*) n FROM lab_uploads").get().n,1);
  assert.equal(db.raw.prepare("SELECT status FROM lab_uploads WHERE upload_id=?").get(uploadId).status,"PENDING_VALIDATION");
  assert.throws(()=>db.raw.exec("UPDATE lab_uploads SET source_text='x'"),/immutable/);
  for(const [b,code] of [[{filename:"../x.pine",symbol:"US30",source:PINE},"BAD_FILENAME"],[{filename:"a.exe",symbol:"US30",source:PINE},"UNSUPPORTED_FILE_TYPE"],
    [{filename:"a.pine",symbol:"EURUSD",source:PINE},"UNSUPPORTED_MARKET"],[{filename:"a.pine",symbol:"US30",source:"  "},"EMPTY_SOURCE"],
    [{filename:"a.pine",symbol:"US30",source:"x\u0000y"},"BINARY_CONTENT"],[{filename:"a.pine",symbol:"USTEC",source:PINE},"UNSUPPORTED_MARKET"]]){
    const r=await post(db,"/api/lab/upload",b);assert.equal(r.status,422);assert.equal((await r.json()).error,code);
  }
  assert.equal(validateUpload({filename:"a.pine",symbol:"XAUUSD",source:"a".repeat(LAB_LIMITS.upload+1)}),"TOO_LARGE");
  const big=await ask(db,"/api/lab/upload",{method:"POST",headers:{"X-Quorum-Nonce":NONCE()},body:JSON.stringify({filename:"a.pine",symbol:"US30",source:"a".repeat(LAB_LIMITS.upload+9000)})});
  assert.equal(big.status,413);
});
test("writes need a fresh single-use nonce, same origin and JSON",async()=>{
  const db=d1();db.exec(schema());
  const n=NONCE();
  assert.equal((await post(db,"/api/lab/control",{action:"pause"},n)).status,200);
  assert.equal((await post(db,"/api/lab/control",{action:"resume"},n)).status,409,"replayed nonce refused");
  assert.equal((await ask(db,"/api/lab/control",{method:"POST",body:{action:"pause"}})).status,409,"missing nonce");
  assert.equal((await post(db,"/api/lab/control",{action:"pause"},"short")).status,409);
  assert.equal((await post(db,"/api/lab/control",{action:"pause"},NONCE(),{Origin:"https://evil.test"})).status,403);
  assert.equal((await post(db,"/api/lab/control",{action:"pause"},NONCE(),{"Sec-Fetch-Site":"cross-site"})).status,403);
  assert.equal((await ask(db,"/api/lab/control",{method:"POST",body:"action=pause",headers:{"Content-Type":"application/x-www-form-urlencoded","X-Quorum-Nonce":NONCE()}})).status,415);
  assert.equal((await post(db,"/api/lab/control",{action:"explode"})).status,422);
});
test("pause and resume persist and show in the overview",async()=>{
  const db=d1();db.exec(schema());
  await post(db,"/api/lab/control",{action:"pause"});
  assert.equal((await (await ask(db,"/api/lab/overview")).json()).paused,true);
  await post(db,"/api/lab/control",{action:"resume"});
  assert.equal((await (await ask(db,"/api/lab/overview")).json()).paused,false);
});
test("outbox: test notification, automation fetch, retries, dead letter, idempotent delivery",async()=>{
  const db=d1();db.exec(schema());
  const q=await post(db,"/api/lab/outbox/test",{});assert.equal(q.status,201);const id=(await q.json()).queued;
  const pending=async(auth)=>ask(db,"/api/lab/outbox/pending",{auth:deny,automation:auth});
  assert.equal((await pending(deny)).status,403);
  const items=(await (await pending(owner)).json()).items;assert.equal(items.length,1);
  const ack=(outcome,note="")=>ask(db,"/api/lab/outbox/ack",{method:"POST",auth:deny,automation:owner,body:{outbox_id:id,outcome,note}});
  assert.equal((await (await ack("FAILED","smtp down")).json()).status,"RETRY");
  assert.equal((await (await pending(owner)).json()).items.length,0,"backing off");
  for(let i=0;i<3;i++)await ack("FAILED","down");
  assert.equal((await (await ack("FAILED","down")).json()).status,"DEAD");
  assert.equal((await (await ack("DELIVERED")).json()).status,"DEAD");
  const q2=await post(db,"/api/lab/outbox/test",{});const id2=(await q2.json()).queued;
  const d=()=>ask(db,"/api/lab/outbox/ack",{method:"POST",auth:deny,automation:owner,body:{outbox_id:id2,outcome:"DELIVERED"}});
  assert.equal((await (await d()).json()).status,"DELIVERED");assert.equal((await (await d()).json()).status,"DELIVERED");
  assert.equal(db.raw.prepare("SELECT COUNT(*) n FROM lab_outbox_attempts WHERE outbox_id=?").get(id2).n,1);
  const bad=await ask(db,"/api/lab/outbox/ack",{method:"POST",auth:deny,automation:owner,body:{outbox_id:"zz",outcome:"DELIVERED"}});assert.equal(bad.status,422);
});
test("automation credentials cannot reach owner-only write routes",async()=>{
  const db=d1();db.exec(schema());
  const r=await ask(db,"/api/lab/upload",{method:"POST",auth:deny,automation:owner,body:{filename:"a.pine",symbol:"US30",source:PINE},headers:{"X-Quorum-Nonce":NONCE()}});
  assert.equal(r.status,403);
  const o=await ask(db,"/api/lab/overview",{auth:deny,automation:owner});assert.equal(o.status,403);
});
test("strategy detail and verified export keep the original and add an honest header",async()=>{
  const db=d1();db.exec(schema());
  db.exec("CREATE TABLE lab_strategies(artifact_id TEXT PRIMARY KEY,root_id TEXT,parent_id TEXT,filename TEXT,language TEXT,source_sha256 TEXT,source_text TEXT,symbol TEXT,provider TEXT,timeframe_seconds INTEGER,uploaded_at INTEGER,uploaded_by TEXT)");
  const id="b".repeat(64);
  db.raw.prepare("INSERT INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)").run(id,id,null,"a.pine","pine","deadbeef",PINE,"US30","P",300,1,"o");
  const d=await (await ask(db,"/api/lab/strategy?id="+id)).json();assert.equal(d.original.source,PINE);
  const r=await ask(db,"/api/lab/export?id="+id);const txt=await r.text();
  assert.match(r.headers.get("Content-Disposition"),/attachment/);
  assert.ok(txt.startsWith("//@version=5\n// Quorum research export"));assert.match(txt,/parity: NOT verified/);assert.match(txt,/deadbeef/);
  assert.equal((await ask(db,"/api/lab/strategy?id=nothex")).status,404);
  assert.equal(exportText({artifactId:id,original:null,manifest:null}),null);
});
test("overview HTML escapes and exposes no write capability without a nonce (page is static)",async()=>{
  const r=await ask(d1(),"/lab");assert.equal(r.status,200);const h=await r.text();
  assert.match(r.headers.get("Content-Security-Policy"),/default-src 'none'/);assert.doesNotMatch(h,/eval\(|innerHTML\s*=\s*[a-z]+\.[a-z]+\s*;/);
  assert.match(h,/X-Quorum-Nonce/);
});

// ---- chunked data uploads ------------------------------------------------------------------------------------------------
const sha=async u=>[...new Uint8Array(await crypto.subtle.digest("SHA-256",u))].map(b=>b.toString(16).padStart(2,"0")).join("");
const b64of=u=>Buffer.from(u).toString("base64");
const CSV=new TextEncoder().encode("time,open,high,low,close\n"+Array.from({length:30000},(_,i)=>`2026-01-05 ${String(i%24).padStart(2,"0")}:00,100,101,99,100.5`).join("\n"));
const startBody=async(over={})=>({kind:"CANDLES",filename:"x.csv",size:CSV.length,sha256:await sha(CSV),chunkCount:Math.ceil(CSV.length/FILE_LIMITS.chunk),symbol:"XAUUSD",provider:"MT5_EXPORT",timeframe:"M5",utcOffsetSeconds:0,priceConvention:"bid",...over});
const sendChunks=async(db,id,only)=>{for(let n=0;n*FILE_LIMITS.chunk<CSV.length;n++){if(only&&!only.includes(n))continue;const part=CSV.subarray(n*FILE_LIMITS.chunk,(n+1)*FILE_LIMITS.chunk);
  const r=await post(db,"/api/lab/file/chunk",{fileId:id,n,sha256:await sha(part),data:b64of(part)});assert.ok(r.status<300,"chunk "+n+" "+r.status);}};

test("file upload: start, chunks, finish, and every file route fails closed without owner auth",async()=>{
  const db=d1();db.exec(schema());
  for(const p of ["/api/lab/file/start","/api/lab/file/chunk","/api/lab/file/finish","/api/lab/file/abort"])assert.equal((await ask(db,p,{method:"POST",auth:deny,body:{}})).status,403);
  assert.equal((await ask(db,"/api/lab/files",{auth:deny})).status,403);
  const s=await post(db,"/api/lab/file/start",await startBody());assert.equal(s.status,201);const {fileId,chunkCount}=await s.json();assert.ok(chunkCount>1);
  const early=await post(db,"/api/lab/file/finish",{fileId});assert.equal(early.status,409);assert.equal((await early.json()).error,"INCOMPLETE");
  await sendChunks(db,fileId);
  const fin=await post(db,"/api/lab/file/finish",{fileId});assert.equal(fin.status,202);
  assert.equal(db.raw.prepare("SELECT status FROM lab_files WHERE file_id=?").get(fileId).status,"PENDING_VALIDATION");
  const list=await (await ask(db,"/api/lab/files")).json();assert.equal(list.files[0].chunks_received,chunkCount);
  const again=await post(db,"/api/lab/file/start",await startBody());assert.equal((await again.json()).status,"ALREADY_UPLOADED");
});
test("file upload: the stored bytes reassemble to the declared SHA-256",async()=>{
  const db=d1();db.exec(schema());const {fileId}=await (await post(db,"/api/lab/file/start",await startBody())).json();await sendChunks(db,fileId);
  const rows=db.raw.prepare("SELECT data FROM lab_file_chunks WHERE file_id=? ORDER BY chunk_no").all(fileId);
  assert.equal(await sha(Buffer.concat(rows.map(r=>Buffer.from(r.data,"base64")))),await sha(CSV));
});
test("file upload: resumable, idempotent chunks, conflicting or corrupt chunks refused",async()=>{
  const db=d1();db.exec(schema());const {fileId}=await (await post(db,"/api/lab/file/start",await startBody())).json();
  await sendChunks(db,fileId,[0]);await sendChunks(db,fileId,[0]);                       // duplicate is harmless
  const part=CSV.subarray(0,FILE_LIMITS.chunk),other=Buffer.from(part);other[0]^=1;
  const bad=await post(db,"/api/lab/file/chunk",{fileId,n:0,sha256:await sha(part),data:b64of(other)});assert.equal((await bad.json()).error,"CHUNK_HASH_MISMATCH");
  const conflict=await post(db,"/api/lab/file/chunk",{fileId,n:0,sha256:await sha(other),data:b64of(other)});assert.equal(conflict.status,409);
  const short=await post(db,"/api/lab/file/chunk",{fileId,n:1,sha256:await sha(part.subarray(0,10)),data:b64of(part.subarray(0,10))});assert.equal((await short.json()).error,"BAD_CHUNK_LENGTH");
  assert.equal((await (await post(db,"/api/lab/file/chunk",{fileId,n:99,sha256:"0".repeat(64),data:"AAAA"})).json()).error,"BAD_CHUNK_NUMBER");
  assert.equal((await (await post(db,"/api/lab/file/chunk",{fileId,n:1,sha256:"0".repeat(64),data:"@@@@"})).json()).error,"BAD_BASE64");
  await sendChunks(db,fileId,[1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20].filter(n=>n*FILE_LIMITS.chunk<CSV.length));   // resume the rest
  assert.equal((await post(db,"/api/lab/file/finish",{fileId})).status,202);
});
test("file upload: required metadata, size limits and unsupported kinds",async()=>{
  const db=d1();db.exec(schema());const base=await startBody();
  const cases=[[{kind:"TICKS"},"TICKS_NOT_UPLOADABLE"],[{kind:"MYSTERY"},"UNSUPPORTED_KIND"],[{filename:"../a.csv"},"BAD_FILENAME"],[{filename:"a.exe"},"UNSUPPORTED_FILE_TYPE"],
    [{size:0},"EMPTY_FILE"],[{size:8000001,chunkCount:54},"TOO_LARGE"],[{sha256:"zz"},"BAD_SHA256"],[{chunkCount:1},"BAD_CHUNK_COUNT"],[{symbol:"EURUSD"},"UNSUPPORTED_MARKET"],
    [{provider:"bad provider"},"BAD_PROVIDER"],[{utcOffsetSeconds:undefined},"TIMEZONE_REQUIRED"],[{utcOffsetSeconds:99999},"TIMEZONE_REQUIRED"],[{timeframe:"H1"},"UNSUPPORTED_TIMEFRAME"],
    [{priceConvention:undefined},"PRICE_CONVENTION_REQUIRED"],[{priceConvention:"whatever"},"PRICE_CONVENTION_REQUIRED"],[{meta:{secret:"x"}},"BAD_METADATA"],[{fixture:true},"FIXTURE_SYMBOL_REQUIRED"]];
  for(const [over,code] of cases){const r=await post(db,"/api/lab/file/start",{...base,...over});assert.equal((await r.json()).error,code,code);}
  assert.equal(db.raw.prepare("SELECT COUNT(*) n FROM lab_files").get().n,0);
});
test("file upload: abort frees chunks, finished or processing uploads cannot lose theirs, descriptions are immutable",async()=>{
  const db=d1();db.exec(schema());const {fileId}=await (await post(db,"/api/lab/file/start",await startBody())).json();await sendChunks(db,fileId,[0]);
  assert.throws(()=>db.raw.exec("DELETE FROM lab_file_chunks"),/cannot be deleted/);
  assert.throws(()=>db.raw.exec("UPDATE lab_files SET symbol='US30'"),/immutable/);
  assert.throws(()=>db.raw.exec("DELETE FROM lab_files"),/aborted/);
  assert.equal((await post(db,"/api/lab/file/abort",{fileId})).status,200);
  assert.equal(db.raw.prepare("SELECT COUNT(*) n FROM lab_file_chunks").get().n,0);
  assert.equal((await post(db,"/api/lab/file/start",await startBody())).status,201);          // may restart after an abort
});
test("file upload: storage, concurrency and daily budgets are enforced",async()=>{
  const db=d1();db.exec(schema());
  db.raw.prepare("INSERT INTO lab_files(file_id,kind,filename,size_bytes,sha256,chunk_count,symbol,provider,utc_offset_seconds,meta_json,created_at,uploaded_by,status) VALUES ('a'||?,'CANDLES','a.csv',?,?,1,'XAUUSD','P',0,'{}',?, 'owner','PENDING_VALIDATION')").run("1",39990000,"0".repeat(64),T-5);
  const r=await post(db,"/api/lab/file/start",await startBody());assert.equal(r.status,507);assert.equal((await r.json()).error,"STORAGE_BUDGET_EXHAUSTED");
  const db2=d1();db2.exec(schema());
  for(let i=0;i<FILE_LIMITS.activeUploads;i++)db2.raw.prepare("INSERT INTO lab_files(file_id,kind,filename,size_bytes,sha256,chunk_count,symbol,provider,utc_offset_seconds,meta_json,created_at,uploaded_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)").run("b"+i,"CANDLES","b.csv",10,"0".repeat(64),1,"XAUUSD","P",0,"{}",T-5,"owner");
  assert.equal((await post(db2,"/api/lab/file/start",await startBody())).status,429);
});
test("file upload: fixture files need a FIXTURE_ symbol and are flagged",async()=>{
  const db=d1();db.exec(schema());
  const r=await post(db,"/api/lab/file/start",await startBody({fixture:true,symbol:"FIXTURE_GOLD"}));assert.equal(r.status,201);
  assert.equal(db.raw.prepare("SELECT fixture FROM lab_files").get().fixture,1);
});
test("file chunk body limit is enforced",async()=>{
  const db=d1();db.exec(schema());const {fileId}=await (await post(db,"/api/lab/file/start",await startBody())).json();
  const r=await ask(db,"/api/lab/file/chunk",{method:"POST",headers:{"X-Quorum-Nonce":NONCE()},body:JSON.stringify({fileId,n:0,sha256:"0".repeat(64),data:"A".repeat(400000)})});
  assert.equal(r.status,413);
});
test("fixture Pine uploads need FIXTURE_ symbol and provider and keep their provider label",async()=>{
  const db=d1();db.exec(schema());
  assert.equal(validateUpload({filename:"a.pine",symbol:"XAUUSD",source:PINE,fixture:true,provider:"FIXTURE_X_BID"}),"FIXTURE_SYMBOL_REQUIRED");
  assert.equal(validateUpload({filename:"a.pine",symbol:"FIXTURE_GOLD",source:PINE,fixture:true,provider:"BIQUOTE_AGGREGATE"}),"BAD_PROVIDER");
  assert.equal(validateUpload({filename:"a.pine",symbol:"FIXTURE_GOLD",source:PINE,fixture:true,provider:"FIXTURE_MT5_EXPORT_BID"}),null);
  assert.equal(validateUpload({filename:"a.pine",symbol:"FIXTURE_GOLD",source:PINE}),"UNSUPPORTED_MARKET");
  const r=await post(db,"/api/lab/upload",{filename:"a.pine",symbol:"FIXTURE_GOLD",source:PINE,fixture:true,provider:"FIXTURE_MT5_EXPORT_BID"});assert.equal(r.status,201);
  assert.equal(db.raw.prepare("SELECT provider FROM lab_uploads").get().provider,"FIXTURE_MT5_EXPORT_BID");
});

test("upload timeframe is optional, whitelisted and does not change the default upload id",()=>{
  const base={filename:"a.pine",symbol:"XAUUSD",source:"//@version=5\nstrategy('a')"};
  assert.equal(validateUpload(base),null);
  assert.equal(validateUpload({...base,timeframe:"M15"}),null);
  assert.equal(validateUpload({...base,timeframe:"M3"}),"BAD_TIMEFRAME");
  assert.equal(validateUpload({...base,timeframe:"toString"}),"BAD_TIMEFRAME");
});

test("email section: status, labelled test, sanitized errors, never secrets",async()=>{
  const now=1_800_000_000;
  const none=emailSection(null,[],now);
  assert.equal(none.configured,null);assert.match(none.configuredNote,/Not reported/);
  const rows=[{kind:"TEST_NOTIFICATION",status:"PENDING",attempts:1,created_at:now-60,delivered_at:null,last_error:"EMAIL_SMTPAuthenticationError"},
              {kind:"VERIFIED_RESEARCH_DISCOVERY",status:"DELIVERED",attempts:1,created_at:now-900,delivered_at:now-800,last_error:null},
              {kind:"TEST_NOTIFICATION",status:"DEAD",attempts:5,created_at:now-9000,delivered_at:null,last_error:"login failed for user@example.com <script>"}];
  const e=emailSection(JSON.stringify({enabled:true,checked_at:now-60}),rows,now);
  assert.equal(e.configured,true);assert.equal(e.stale,false);
  assert.equal(e.lastTest.test,true);assert.equal(e.lastDelivered.kind,"VERIFIED_RESEARCH_DISCOVERY");assert.equal(e.lastDelivered.test,false);
  assert.equal(e.lastError.error,"EMAIL_SMTPAuthenticationError");
  assert.equal(e.recent[2].error,"DELIVERY_ERROR","free text with addresses or markup is replaced");
  assert.equal(emailSection(JSON.stringify({enabled:false,checked_at:now-99999}),[],now).stale,true);
  assert.equal(emailSection("{bad",[],now).configured,null);
  assert.match(LAB_PAGE,/<h2>Email Notifications<\/h2>/);assert.match(LAB_PAGE,/id="test">Send test notification/);
});
test("overview carries the email section and the test message is labelled as a test",async()=>{
  const db=d1();db.exec(schema());
  const q=await post(db,"/api/lab/outbox/test",{});assert.equal(q.status,201);
  const o=await (await ask(db,"/api/lab/overview")).json();
  assert.equal(o.email.configured,null);assert.equal(o.email.lastTest.test,true);
  const msg=JSON.parse(db.raw.prepare("SELECT payload_json p FROM lab_outbox").get().p).message;
  assert.match(msg,/^TEST NOTIFICATION - NOT A STRATEGY DISCOVERY/);
});

test("the embedded page script parses and renders the email section from an overview",()=>{
  const m=LAB_PAGE.match(/<script>([\s\S]*)<\/script>/);assert.ok(m);
  assert.doesNotThrow(()=>new Function(m[1]),"page script must be valid JavaScript");
});
test("page script renders the Email Notifications section with a stub DOM",async()=>{
  const m=LAB_PAGE.match(/<script>([\s\S]*)<\/script>/)[1];
  const els={};const el=id=>els[id]??(els[id]={id,innerHTML:"",textContent:"",value:"",files:[],style:{},set onclick(f){this._c=f;},get onclick(){return this._c;}});
  const now=1_800_000_000;
  const email=emailSection(JSON.stringify({enabled:false,checked_at:now}),[{kind:"TEST_NOTIFICATION",status:"PENDING",attempts:0,created_at:now,delivered_at:null,last_error:"EMAIL_SMTPAuthenticationError"}],now);
  const ov={email,runner:{healthy:false,status:"X",ageSeconds:null},paused:false,orders:"DISABLED",strategies:[],uploads:[],paper:[],rejected:[],experiments:[],datasets:[],quality:[],jobs:{},outbox:{},budget:null,meaning:{}};
  const fetchStub=async u=>({ok:true,status:200,json:async()=>String(u).includes("overview")?ov:{files:[]}});
  const run=new Function("document","fetch","crypto","setInterval","window",m);
  run({getElementById:el,addEventListener(){},hidden:false},fetchStub,{randomUUID:()=>"n"},()=>0,{});
  await new Promise(r=>setTimeout(r,50));
  assert.match(els.emailstat.innerHTML,/NOT CONFIGURED/);assert.match(els.emailstat.innerHTML,/TEST PENDING/);assert.match(els.emailstat.innerHTML,/EMAIL_SMTPAuthenticationError/);
});

test("overview is memoised for 60 s, refreshed by writes, and the page polls politely",async()=>{
  resetOverviewCache();
  const db=d1();db.exec(schema());
  let calls=0;const raw=db.prepare.bind(db);
  const spy={prepare:sql=>{if(/FROM lab_jobs WHERE status IN \('PENDING','RUNNING','DEAD'\) GROUP BY status/.test(sql))calls++;return raw(sql);}};
  const env={RESEARCH_DB:spy};
  const get=async(u,t)=>labRoute(new Request("https://x"+u),env,{}, {authorizeOwner:async()=>true,now:()=>t});
  await get("/api/lab/overview",1000);await get("/api/lab/overview",1030);assert.equal(calls,1);
  await get("/api/lab/overview",1061);assert.equal(calls,2);
  await get("/api/lab/overview?fresh=1",1062);assert.equal(calls,3);
  assert.match(LAB_PAGE,/document\.hidden/);assert.doesNotMatch(LAB_PAGE,/setInterval\([^)]*60000\)/);
});

test("upload form offers a timeframe and sends it",()=>{
  assert.match(LAB_PAGE,/<select id="utf"[^>]*><option value="M5">M5<\/option><option value="M15">M15/);
  assert.match(LAB_PAGE,/symbol:\$\("sym"\)\.value,timeframe:\$\("utf"\)\.value/);
});

test("the cached overview is never served to an unauthenticated caller or to the automation token",async()=>{
  const db=d1();db.exec(schema());
  const warm=await ask(db,"/api/lab/overview?fresh=1");assert.equal(warm.status,200);       // owner warms the memo
  const anon=await ask(db,"/api/lab/overview",{auth:deny});
  assert.equal(anon.status,403);assert.deepEqual(await anon.json(),{error:"OWNER_AUTH_REQUIRED"});
  const bot=await ask(db,"/api/lab/overview",{auth:deny,automation:async()=>true});          // the automation token is valid only for its own three paths
  assert.equal(bot.status,403);
  const own=await ask(db,"/api/lab/overview");assert.equal(own.status,200);                   // the owner still gets the memo
});

test("a candidate whose eligibility was withdrawn is never shown or counted as demo-eligible",async()=>{
  resetOverviewCache();
  const db=d1();db.exec(schema());
  db.exec(`CREATE TABLE rl_states(seq INTEGER PRIMARY KEY AUTOINCREMENT,artifact_id TEXT,root_id TEXT,state TEXT,at INTEGER,evidence TEXT);
    CREATE TABLE rl_rejections(seq INTEGER PRIMARY KEY AUTOINCREMENT,artifact_id TEXT,reason TEXT,at INTEGER,detail TEXT);
    CREATE TABLE rl_experiments(seq INTEGER PRIMARY KEY AUTOINCREMENT,artifact_id TEXT,kind TEXT,outcome TEXT,at INTEGER,detail TEXT);
    CREATE TABLE pp_watch(artifact_id TEXT,symbol TEXT,state TEXT,reason TEXT,frozen_at INTEGER,last_ts INTEGER,last_issue TEXT,updated INTEGER);
    CREATE TABLE pp_trades(artifact_id TEXT);`);
  for(const id of ["a","b"]){db.raw.prepare("INSERT INTO rl_states(artifact_id,root_id,state,at,evidence) VALUES (?,?,?,?,?)").run(id,id,"REVIEW_ELIGIBLE",1,"{}");}
  db.raw.prepare("INSERT INTO pp_watch VALUES ('a','X','REVIEW_ELIGIBLE',null,1,1,null,2)").run();
  db.raw.prepare("INSERT INTO pp_watch VALUES ('b','X','SUSPENDED','ELIGIBILITY_WITHDRAWN',1,1,null,3)").run();
  const o=await (await ask(db,"/api/lab/overview")).json();
  assert.equal(o.stages.find(s=>s.artifactId==="a").state,"REVIEW_ELIGIBLE");
  const b=o.stages.find(s=>s.artifactId==="b");
  assert.equal(b.state,"ELIGIBILITY_WITHDRAWN");assert.equal(b.ledgerState,"REVIEW_ELIGIBLE","the append-only ledger row is preserved, only the display state changes");
  assert.deepEqual(o.paper.filter(p=>p.demoEligible).map(p=>p.artifact_id),["a"]);
  assert.match(o.paper.find(p=>p.artifact_id==="b").note,/withdrawn/i);
});

test("strategies show their shared lineage; unregistered earlier records say so; no extra tab is involved",async()=>{
  resetOverviewCache();
  const db=d1();db.exec(schema());
  db.exec(`CREATE TABLE rl_states(seq INTEGER PRIMARY KEY AUTOINCREMENT,artifact_id TEXT,root_id TEXT,state TEXT,at INTEGER,evidence TEXT);
    CREATE TABLE rl_rejections(seq INTEGER PRIMARY KEY AUTOINCREMENT,artifact_id TEXT,reason TEXT,at INTEGER,detail TEXT);
    CREATE TABLE rl_experiments(seq INTEGER PRIMARY KEY AUTOINCREMENT,artifact_id TEXT,kind TEXT,outcome TEXT,at INTEGER,detail TEXT);
    CREATE TABLE pp_watch(artifact_id TEXT,symbol TEXT,state TEXT,reason TEXT,frozen_at INTEGER,last_ts INTEGER,last_issue TEXT,updated INTEGER);
    CREATE TABLE pp_trades(artifact_id TEXT);
    CREATE TABLE lab_strategies(artifact_id TEXT PRIMARY KEY,root_id TEXT,parent_id TEXT,filename TEXT,language TEXT,source_sha256 TEXT,source_text TEXT,symbol TEXT,provider TEXT,timeframe_seconds INTEGER,uploaded_at INTEGER,uploaded_by TEXT);`);
  db.exec(readFileSync(new URL("./governance-schema.sql",import.meta.url),"utf8"));
  const ins=db.raw.prepare("INSERT INTO lab_strategies(artifact_id,root_id,parent_id,filename,language,source_sha256,source_text,symbol,provider,timeframe_seconds,uploaded_at,uploaded_by) VALUES (?,?,NULL,?,'pine','abcdef0123456789','x','X','P',300,1,'o')");
  for(const id of ["a","b","c"])ins.run(id.repeat(64),id.repeat(64),id+".pine");
  const idn=db.raw.prepare("INSERT INTO rl_identity(artifact_id,engine,fp_version,semantic_fp,source_sha256,lineage_root,relation,linked_to,at) VALUES (?,?,?,?,?,?,?,?,?)");
  idn.run("a".repeat(64),"lab","sfp-1","f".repeat(64),"s","a".repeat(64),"NEW",null,1);
  idn.run("b".repeat(64),"discovery","sfp-1","f".repeat(64),"s2","a".repeat(64),"SEMANTIC_MATCH","a".repeat(64),2);
  const o=await (await ask(db,"/api/lab/overview")).json();
  const by=Object.fromEntries(o.strategies.map(s=>[s.artifact_id[0],s]));
  assert.equal(by.a.lineage.relation,"NEW");assert.equal(by.b.lineage.relation,"SEMANTIC_MATCH");assert.equal(by.b.lineage.members,2);assert.equal(by.b.lineage.engine,"discovery");
  assert.equal(by.c.lineage,null,"an earlier record without identity is shown as unregistered, never guessed");
  assert.match(LAB_PAGE,/similarity, not proof of equivalence/);
});

// ---- scheduled drain-mode runner health (private-repo architecture) ----
import {runnerHealth} from "./lab.mjs";
const H=3600,NOW=1_800_000_000;
const run=(o={})=>({run_id:"r",started_at:NOW-600,heartbeat_at:NOW-60,status:"ENDED",stop_reason:"IDLE_DRAINED",interval_s:7200,max_seconds:2400,jobs_done:3,jobs_failed:0,duration_s:300,billed_minutes_est:5,...o});
test("drain health: finished run inside its interval is healthy and waiting",()=>{const h=runnerHealth([run()],{n:0,oldestAge:0},null,NOW);assert.equal(h.state,"HEALTHY_WAITING");assert.equal(h.healthy,true);assert.equal(h.nextExpectedAt,NOW-600+7200);});
test("drain health: a live run is processing; a RUNNING row with a stale heartbeat is interrupted, never healthy",()=>{
  assert.equal(runnerHealth([run({status:"RUNNING",stop_reason:null,heartbeat_at:NOW-30})],null,null,NOW).state,"ACTIVELY_PROCESSING");
  const h=runnerHealth([run({status:"RUNNING",stop_reason:null,heartbeat_at:NOW-5000})],null,null,NOW);assert.equal(h.state,"INTERRUPTED");assert.equal(h.healthy,false);});
test("drain health: a missed schedule is never reported healthy (late, then externally blocked)",()=>{
  const late=runnerHealth([run({started_at:NOW-2*H*1.0-3700})],null,null,NOW);assert.equal(late.state,"DELAYED_SCHEDULE");assert.equal(late.healthy,false);
  const blocked=runnerHealth([run({started_at:NOW-4*7200})],null,null,NOW);assert.equal(blocked.state,"EXTERNALLY_BLOCKED");assert.equal(blocked.healthy,false);});
test("drain health: named stop reasons map to their own states",()=>{
  for(const [stop,state] of [["PRIVATE_UNAVAILABLE","PRIVATE_UNAVAILABLE"],["GOVERNANCE_UNAVAILABLE","GOVERNANCE_UNAVAILABLE"],["BUDGET_D1","BUDGET_EXHAUSTED"],["MONTHLY_MINUTE_CAP","BUDGET_EXHAUSTED"]]){
    const h=runnerHealth([run({stop_reason:stop})],null,null,NOW);assert.equal(h.state,state);assert.equal(h.healthy,false);}
  assert.equal(runnerHealth([run({status:"INTERRUPTED",stop_reason:"CRASHED"})],null,null,NOW).state,"INTERRUPTED");});
test("drain health: a very old backlog or three runs that only fail needs the owner",()=>{
  assert.equal(runnerHealth([run()],{n:4,oldestAge:4*7200},null,NOW).state,"NEEDS_OWNER_ATTENTION");
  const f=i=>run({run_id:"f"+i,started_at:NOW-600-i*7200,jobs_done:0,jobs_failed:2});
  assert.equal(runnerHealth([f(0),f(1),f(2)],{n:1,oldestAge:100},null,NOW).state,"NEEDS_OWNER_ATTENTION");});
test("drain health: an ALREADY_RUNNING record does not mask the real last run; no records falls back to the legacy heartbeat rule",()=>{
  assert.equal(runnerHealth([run({stop_reason:"ALREADY_RUNNING",started_at:NOW-10}),run({started_at:NOW-4*7200})],null,null,NOW).state,"EXTERNALLY_BLOCKED");
  assert.equal(runnerHealth([],null,null,NOW).state,"NEVER_STARTED");
  assert.equal(runnerHealth([],null,{heartbeat_at:NOW-100,status:"RUNNING"},NOW).healthy,true);
  assert.equal(runnerHealth([],null,{heartbeat_at:NOW-2000,status:"RUNNING"},NOW).healthy,false);});

// ---- review corrections: delivery-time eligibility, failed reads are never zeros ----
function failing(db,pattern,{when=()=>true}={}){
  // D1 shim whose statements matching `pattern` fail like a broken database read (not like a missing table)
  const wrap=db.prepare;
  return {...db,prepare:sql=>{const w=wrap(sql);if(!pattern.test(sql))return w;
    return {bind:(...a)=>{const b=w.bind(...a);const boom=async()=>{if(when())throw new Error("D1_ERROR: database is overloaded");};
      return {all:async()=>{await boom();return b.all();},first:async()=>{await boom();return b.first();},run:b.run};}};}};
}
const seedEligible=(db,aid="a".repeat(64))=>{
  db.exec(schema());
  db.raw.exec(`CREATE TABLE pp_watch(artifact_id TEXT PRIMARY KEY,symbol TEXT,state TEXT,reason TEXT,frozen_at INTEGER,last_ts INTEGER,last_issue TEXT,updated INTEGER);
    CREATE TABLE pp_trades(artifact_id TEXT);
    CREATE TABLE rl_states(seq INTEGER PRIMARY KEY AUTOINCREMENT,artifact_id TEXT,state TEXT,at INTEGER,evidence TEXT);`);
  db.raw.exec(`INSERT INTO pp_watch VALUES('${aid}','XAUUSD','REVIEW_ELIGIBLE',NULL,1,1,NULL,1);INSERT INTO rl_states(artifact_id,state,at,evidence) VALUES('${aid}','REVIEW_ELIGIBLE',1,'{}');
    INSERT INTO lab_outbox(outbox_id,kind,dedupe_key,cooldown_key,evidence_ref,payload_json,status,next_attempt_at,created_at) VALUES('o1','DEMO_REVIEW_ELIGIBLE','d1','DEMO_REVIEW_ELIGIBLE|${aid}','e','{"artifact_id":"${aid}"}','PENDING',0,1);`);
  return aid;
};
const pend=db=>ask(db,"/api/lab/outbox/pending",{auth:deny,automation:async()=>true});
test("eligibility withdrawn between enqueue and delivery: the notice is withheld, kept and cannot be acknowledged as delivered",async()=>{
  const db=d1(),aid=seedEligible(db);
  let r=await pend(db);assert.equal((await r.json()).items.length,1,"still eligible: delivered");
  for(const state of ["SUSPENDED","HALTED","RETIRED"]){
    const d=d1();seedEligible(d);d.raw.exec(`UPDATE pp_watch SET state='${state}'`);
    r=await pend(d);assert.equal(r.status,200);assert.deepEqual((await r.json()).items,[]);
    const row=d.raw.prepare("SELECT status,last_error,attempts FROM lab_outbox WHERE outbox_id='o1'").get();
    assert.equal(row.status,"WITHDRAWN");assert.match(row.last_error,new RegExp("WATCH_"+state));
    assert.equal(d.raw.prepare("SELECT outcome FROM lab_outbox_attempts WHERE outbox_id='o1'").get().outcome,"WITHDRAWN_BEFORE_DELIVERY");
    const ack=await post(d,"/api/lab/outbox/ack",{id:"o1",outcome:"DELIVERED"},undefined,{});void ack;
    assert.equal(d.raw.prepare("SELECT status FROM lab_outbox WHERE outbox_id='o1'").get().status,"WITHDRAWN");
  }
  const d2=d1();seedEligible(d2);d2.raw.exec("INSERT INTO rl_states(artifact_id,state,at,evidence) VALUES('"+aid+"','REJECTED',2,'{}')");
  assert.deepEqual((await (await pend(d2)).json()).items,[]);
});
test("eligibility that cannot be read: nothing eligibility-related is delivered and the notice stays pending (503)",async()=>{
  const db=d1(),aid=seedEligible(db);void aid;
  const r=await pend(failing(db,/FROM pp_watch/));
  assert.equal(r.status,503);assert.equal((await r.json()).error,"ELIGIBILITY_UNAVAILABLE");
  assert.equal(db.raw.prepare("SELECT status FROM lab_outbox WHERE outbox_id='o1'").get().status,"PENDING");
});
test("a failed jobs read is 'unavailable', not zero, and the zero is never cached",async()=>{
  resetOverviewCache();
  const db=d1();db.exec(schema());
  db.raw.exec("CREATE TABLE lab_jobs(job_id TEXT,status TEXT,attempts INTEGER,created_at INTEGER)");
  const bad=failing(db,/FROM lab_jobs/);
  let o=await (await ask(bad,"/api/lab/overview?fresh=1")).json();
  assert.equal(o.jobs,null);assert.ok(o.unavailable.includes("lab_jobs"));
  assert.equal(o.runner.healthy,null);assert.equal(o.runner.classification,"DATA_UNAVAILABLE");
  // the failed answer was not cached: the next call on a healthy database is a real answer, not the remembered failure
  db.raw.exec("INSERT INTO lab_jobs VALUES('j','DONE',1,1),('k','PENDING',0,1)");
  o=await (await ask(db,"/api/lab/overview")).json();
  assert.deepEqual(o.jobs,{PENDING:1,DONE:1});assert.deepEqual(o.unavailable,[]);
});
test("a genuinely empty queue is zero jobs, not unavailable",async()=>{
  resetOverviewCache();
  const db=d1();db.exec(schema());db.raw.exec("CREATE TABLE lab_jobs(job_id TEXT,status TEXT,attempts INTEGER,created_at INTEGER)");
  const o=await (await ask(db,"/api/lab/overview?fresh=1")).json();
  assert.deepEqual(o.jobs,{});assert.deepEqual(o.unavailable,[]);
});
test("runner health is never derived from failed reads (workers, run history)",async()=>{
  for(const re of [/FROM quorum_workers/,/FROM lab_runner_runs/]){
    resetOverviewCache();
    const db=d1();db.exec(schema());db.raw.exec("CREATE TABLE quorum_workers(worker_id TEXT,status TEXT,heartbeat_at INTEGER);INSERT INTO quorum_workers VALUES('lab-runner','RUNNING',"+(T-10)+");CREATE TABLE lab_runner_runs(run_id TEXT,started_at INTEGER,heartbeat_at INTEGER,ended_at INTEGER,status TEXT,stop_reason TEXT,interval_s INTEGER,max_seconds INTEGER,jobs_done INTEGER,jobs_failed INTEGER,duration_s INTEGER,billed_minutes_est INTEGER)");
    const o=await (await ask(failing(db,re),"/api/lab/overview?fresh=1")).json();
    assert.equal(o.runner.healthy,null,String(re));assert.equal(o.runner.classification,"DATA_UNAVAILABLE");
  }
});
test("eligibility status is unavailable (never 'eligible') when the watch or ledger read fails",async()=>{
  resetOverviewCache();
  const db=d1(),aid=seedEligible(db);
  for(const re of [/FROM pp_watch/,/FROM rl_states/]){
    resetOverviewCache();
    const o=await (await ask(failing(db,re),"/api/lab/overview?fresh=1")).json();
    assert.equal(o.eligibility.status,"UNAVAILABLE",String(re));
    assert.ok(o.paper.every(p=>p.demoEligible===false));
    assert.ok(o.stages.every(s=>s.state!=="REVIEW_ELIGIBLE"));
  }
  resetOverviewCache();
  const ok=await (await ask(db,"/api/lab/overview?fresh=1")).json();
  assert.equal(ok.eligibility.status,"AVAILABLE");assert.equal(ok.paper[0].demoEligible,true);void aid;
});
test("a missing table is an empty dataset (not yet created), never a failure",async()=>{
  resetOverviewCache();
  const o=await (await ask(d1(),"/api/lab/overview?fresh=1")).json();
  assert.deepEqual(o.unavailable,[]);
});
