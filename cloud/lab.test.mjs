import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {DatabaseSync} from "node:sqlite";
import {labRoute,validateUpload,exportText,LAB_LIMITS} from "./lab.mjs";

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
