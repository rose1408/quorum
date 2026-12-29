// Quorum T1C: supplemental rehearsal on NEW throwaway resources. Closes T1B criteria 6 and 9 (two upload/activate/rollback cycles with every propagation attempt recorded; a rollback while cron drift is present; separate cron restoration).
// usage (Windows CMD or any shell; Node 20+; the kit folder must contain deploy-inherit.mjs and snapshot.mjs next to this file):
//   set CF_API_TOKEN=...        (short-lived token for the throwaway account scope; never printed, written or sent anywhere except the official Cloudflare API)
//   node t1c.mjs <accountId> run        creates the two throwaway resources, runs the whole rehearsal, writes t1c-evidence.zip, STOPS before cleanup
//   node t1c.mjs <accountId> cleanup    only after independent evidence review; asks for an explicit typed confirmation, deletes ONLY the two throwaway resources
// Safety: exact names only; production baseline and all five protected databases verified before any change; test-only overrides refused in a live run; (Worker quorum-t1c-test, database quorum-t1c-test-db), the five existing database UUIDs and the production Worker are protected; every mutation is preceded by the checks. Only a LOCAL mock (QUORUM_TEST_API_BASE=http://127.0.0.1:<port>) may replace the official API.
import {readFileSync,writeFileSync,mkdirSync,existsSync,readdirSync,statSync,appendFileSync,rmSync} from "node:fs";
import {join,dirname,relative} from "node:path";import {fileURLToPath} from "node:url";import {spawn} from "node:child_process";
import {createInterface} from "node:readline/promises";import {createHash} from "node:crypto";import {deflateRawSync} from "node:zlib";
const HERE=dirname(fileURLToPath(import.meta.url));
const WORKER="quorum-t1c-test",DBNAME="quorum-t1c-test-db",PROD_WORKER="quorum-ai",PROD_VERSION="43b343b6-dd9e-4c16-a169-25a7a839e200";
const PROTECTED_DBS=new Set(["fd1c8249-14f6-4782-87ab-01621c40c6e7","30ae81ab-b3e4-4495-886b-4940079ba778","3b21620c-a575-4820-a8c1-f1d271a095c5","f1aabc02-5767-4b88-be14-25677092e369","2efc1b10-91b4-486a-abbc-2f878fcd8ab2"]);
const [acct,cmd]=process.argv.slice(2),TOKEN=process.env.CF_API_TOKEN||"",TESTBASE=process.env.QUORUM_TEST_API_BASE,OFFICIAL="https://api.cloudflare.com/client/v4";
const redact=t=>{let s=String(t);if(TOKEN)s=s.split(TOKEN).join("[token]");return s;};
const hardDie=m=>{console.error(redact("STOP: "+m));process.exit(1);};
// Test-only overrides must never be able to touch a live rehearsal: without a local mock API they are refused, not ignored.
if(!TESTBASE)for(const k of["QUORUM_POLL_MS","QUORUM_RT_TRIES","QUORUM_T1C_DIR","QUORUM_TEST_RUNTIME_URL","DEPLOY_TEST"])if(process.env[k]!==undefined)hardDie(`${k} is a test-only setting and is present in this window. Clear it (CMD: set ${k}=) and run again, so that it cannot affect a live rehearsal`);
if(TESTBASE&&!/^http:\/\/127\.0\.0\.1:\d+$/.test(TESTBASE))hardDie("QUORUM_TEST_API_BASE may only be http://127.0.0.1:<port> (a local mock)");
if(process.env.QUORUM_TEST_RUNTIME_URL&&!/^http:\/\/127\.0\.0\.1:\d+(\/|$)/.test(process.env.QUORUM_TEST_RUNTIME_URL))hardDie("QUORUM_TEST_RUNTIME_URL may only point at a local mock");
const TESTMODE=!!TESTBASE;
const POLL=TESTMODE?Math.min(5000,Math.max(10,Number(process.env.QUORUM_POLL_MS)||5000)):5000,RT_TRIES=TESTMODE?Math.max(1,Number(process.env.QUORUM_RT_TRIES)||48):48;
const E=(TESTMODE&&process.env.QUORUM_T1C_DIR)||"t1c-evidence",STATE="t1c-state.json";
const sleep=ms=>new Promise(r=>setTimeout(r,ms));const now=()=>new Date().toISOString();
mkdirSync(join(E,"logs"),{recursive:true});
const events=[];if(existsSync(join(E,"events.jsonl")))for(const l of readFileSync(join(E,"events.jsonl"),"utf8").split("\n")){if(l.trim())try{events.push(JSON.parse(l));}catch{}}   // propagation evidence survives restarts
function ev(type,data={}){const r={utc:now(),type,...data};events.push(r);try{appendFileSync(join(E,"events.jsonl"),redact(JSON.stringify(r))+"\n");}catch{}return r;}
const die=m=>{console.error(redact("STOP: "+m));ev("stop",{reason:m});process.exit(1);};
process.on("uncaughtException",e=>die("unexpected error: "+(e&&e.message||e)));process.on("unhandledRejection",e=>die("unexpected error: "+(e&&e.message||e)));
const say=m=>console.log(redact(m));
if(!/^[0-9a-f]{32}$/.test(acct||""))die("usage: node t1c.mjs <accountId: 32 hex characters> run|cleanup");
if(!["run","cleanup"].includes(cmd))die("second argument must be run or cleanup");
if(!TOKEN)die("set CF_API_TOKEN in this window first");
const BASE=TESTBASE||OFFICIAL;
let state=existsSync(STATE)?JSON.parse(readFileSync(STATE,"utf8")):{done:{}};const save=()=>writeFileSync(STATE,JSON.stringify(state,null,2));
const api=async(m,p,b,{ok404=false,multipart=false}={})=>{const r=await fetch(BASE+p,{method:m,headers:{Authorization:"Bearer "+TOKEN,...(b&&!multipart?{"Content-Type":"application/json"}:{})},body:multipart?b:b===undefined?undefined:JSON.stringify(b),signal:AbortSignal.timeout(90000)});
  const j=await r.json().catch(()=>({}));if(r.status===404&&ok404)return null;
  if(!r.ok||j.success===false)die(m+" "+p.replace(/\?.*/,"").replace(acct,"<acct>")+" -> HTTP "+r.status+" "+JSON.stringify((j.errors||[]).map(e=>({code:e.code,message:e.message}))).slice(0,300));return j.result;};
const A=`/accounts/${acct}/workers/scripts/${WORKER}`;
const confirm=async w=>{const rl=createInterface({input:process.stdin,output:process.stdout});const a=(await rl.question(`Type exactly  ${w}  to continue, anything else aborts: `)).trim();rl.close();if(a!==w)die("not confirmed; nothing was changed");};
const activeOf=async(name=WORKER)=>{const d=await api("GET",`/accounts/${acct}/workers/scripts/${name}/deployments`,undefined,{ok404:true});const cur=d&&(d.deployments||[])[0];const v=(cur&&cur.versions)||[];return v.length===1&&v[0].percentage===100?v[0].version_id:null;};
const schedulesOf=async()=>{const r=await api("GET",A+"/schedules");return(r.schedules||[]).map(s=>s.cron);};
const setCron=async c=>{await api("PUT",A+"/schedules",[{cron:c}]);const got=await schedulesOf();if(got.length!==1||got[0]!==c)die("cron check after the change: expected only "+c+" but the API reports "+JSON.stringify(got));return got;};
const d1q=async(uuid,sql)=>{const r=await api("POST",`/accounts/${acct}/d1/database/${uuid}/query`,{sql,params:[]});return((r&&r[0])||{}).results||[];};
function run(script,args,{stdin="",name}){return new Promise(res=>{const env={PATH:process.env.PATH,SystemRoot:process.env.SystemRoot,CF_API_TOKEN:TOKEN,DEPLOY_TEST:"1",QUORUM_POLL_MS:String(POLL)};if(TESTBASE)env.QUORUM_TEST_API_BASE=TESTBASE;
  const t0=Date.now();const p=spawn(process.execPath,[join(HERE,script),...args],{cwd:process.cwd(),env});let out="";p.stdout.on("data",d=>out+=d);p.stderr.on("data",d=>out+=d);p.stdin.end(stdin);
  p.on("close",code=>{out=redact(out);let fn=join(E,"logs",name+".txt");if(existsSync(fn))fn=join(E,"logs",name+"-rerun-"+Date.now()+".txt");writeFileSync(fn,`# ${script} ${args.join(" ")}\n# exit ${code}  elapsed_ms ${Date.now()-t0}\n${out}`);ev("command",{name,script,exit:code,elapsed_ms:Date.now()-t0});res({code,out,ms:Date.now()-t0});});});}
// ---- runtime
const workerCode=l=>`export default{async fetch(req,env){let rec="missing";try{const r=await env.DB.prepare("select v from t1c_record where id=1").first();rec=r?r.v:"none";}catch(e){rec="error";}return new Response("${l} | secret "+(env.DUMMY?"present":"missing")+" | plain="+env.PLAIN+" | d1 "+(env.DB?"bound":"missing")+" | record="+rec);}};\n`;
const full=l=>`${l} | secret present | plain=hello | d1 bound | record=t1c-original`;
let RTURL=null;
const pollRuntime=async(label,expect)=>{const t0=Date.now(),attempts=[];for(let i=1;i<=RT_TRIES;i++){let status=null,body="",hit=false;
  try{const r=await fetch(RTURL,{redirect:"manual",signal:AbortSignal.timeout(15000)});status=r.status;const t=await r.text();body=t.slice(0,160);hit=status===200&&t===expect;if(status>=300&&status<400)body="redirect to "+String(r.headers.get("location")||"?").slice(0,80)+" (rejected)";}catch(e){body="fetch error "+String(e.message).slice(0,60);}
  attempts.push({attempt:i,elapsed_ms:Date.now()-t0,status,response:body,match:hit});ev("runtime_attempt",{label,attempt:i,elapsed_ms:Date.now()-t0,status,response:body,match:hit});if(hit){say(`  runtime ${label}: HTTP 200 and exact response after ${i} attempt(s), ${Date.now()-t0} ms`);return {ok:true,attempts};}await sleep(POLL);}
  say(`  runtime ${label}: NOT matched in ${RT_TRIES} attempts`);return {ok:false,attempts};};
// compare exit 0 = IDENTICAL. Exit 2 is accepted ONLY when the single unverified item is domains.json (its endpoint is unavailable on some accounts; the T1 package already allows that) and it is recorded as such, never silently.
const same=r=>r.code===0||(r.code===2&&(r.out.match(/^UNVERIFIED\s+(\S+)/gm)||[]).map(x=>x.split(/\s+/)[1]).join()==="domains.json"&&!/^(DIFFERS|MISSING|KEY MISMATCH)/m.test(r.out));
const sameNote=r=>r.code===0?"IDENTICAL":"IDENTICAL except domains.json UNVERIFIED (endpoint unavailable; verify custom domains in the dashboard)";
const prodCheck=async()=>{const d=await api("GET",`/accounts/${acct}/workers/scripts/${PROD_WORKER}/deployments`,undefined,{ok404:true});if(d===null)return {readable:false};const cur=(d.deployments||[])[0];const v=(cur&&cur.versions)||[];const active=v.length===1&&v[0].percentage===100?v[0].version_id:null;return {readable:true,active,unchanged:active===PROD_VERSION};};
const prodRequire=async when=>{const p=await prodCheck();if(!p.readable)die(`production Worker ${PROD_WORKER} is not readable with this token (${when}), so the approved baseline cannot be verified. Nothing was changed. Add read access for Workers Scripts to the token, or have ChatGPT verify and re-run.`);if(!p.unchanged)die(`production Worker active version is ${p.active}, not the approved baseline ${PROD_VERSION} (${when}). Nothing was changed.`);return p;};
const accept=(id,ok,detail)=>{state.acceptance=state.acceptance||{};state.acceptance[id]={ok,detail,utc:now()};save();ev("acceptance",{id,ok,detail});say(`  ${ok?"PASS":"FAIL"} ${id}: ${detail}`);if(!ok)die("acceptance check "+id+" failed; resources are left in place for review (nothing is deleted automatically)");};
const phase=async(name,fn)=>{if(state.done[name])return say(`phase ${name}: already done`);say(`\n== phase ${name}`);ev("phase_start",{name});await fn();state.done[name]=true;save();ev("phase_done",{name});};
// ---- zip (store-less deflate, no dependencies)
const crcT=(()=>{const t=[];for(let n=0;n<256;n++){let c=n;for(let k=0;k<8;k++)c=c&1?0xEDB88320^(c>>>1):c>>>1;t[n]=c>>>0;}return t;})();
const crc32=b=>{let c=0xFFFFFFFF;for(const x of b)c=crcT[(c^x)&255]^(c>>>8);return(c^0xFFFFFFFF)>>>0;};
function makeZip(files,out){const chunks=[],cd=[];let off=0;for(const[name,buf]of files){const nb=Buffer.from(name),d=deflateRawSync(buf),crc=crc32(buf);const h=Buffer.alloc(30);h.writeUInt32LE(0x04034b50,0);h.writeUInt16LE(20,4);h.writeUInt16LE(0x0800,6);h.writeUInt16LE(8,8);h.writeUInt32LE(0x58210000,10);h.writeUInt32LE(crc,14);h.writeUInt32LE(d.length,18);h.writeUInt32LE(buf.length,22);h.writeUInt16LE(nb.length,26);
  chunks.push(h,nb,d);const c=Buffer.alloc(46);c.writeUInt32LE(0x02014b50,0);c.writeUInt16LE(20,4);c.writeUInt16LE(20,6);c.writeUInt16LE(0x0800,8);c.writeUInt16LE(8,10);c.writeUInt32LE(0x58210000,12);c.writeUInt32LE(crc,16);c.writeUInt32LE(d.length,20);c.writeUInt32LE(buf.length,24);c.writeUInt16LE(nb.length,28);c.writeUInt32LE(off,42);cd.push(c,nb);off+=30+nb.length+d.length;}
  const cdb=Buffer.concat(cd),e=Buffer.alloc(22);e.writeUInt32LE(0x06054b50,0);e.writeUInt16LE(files.length,8);e.writeUInt16LE(files.length,10);e.writeUInt32LE(cdb.length,12);e.writeUInt32LE(off,16);writeFileSync(out,Buffer.concat([...chunks,cdb,e]));}
const walk=(d,base=d)=>readdirSync(d).flatMap(f=>{const p=join(d,f);return statSync(p).isDirectory()?walk(p,base):[p];});

if(cmd==="cleanup"){
  if(!state.done.archive||!state.dbUuid||!state.acct)die("no finished rehearsal state here: run `node t1c.mjs <acct> run` first, in this folder, and have its evidence reviewed");
  if(state.acct!==acct)die("this folder's rehearsal was made for a different account id; refusing");
  if(PROTECTED_DBS.has(state.dbUuid))die("the recorded database UUID is a protected production-account database");
  await prodRequire("before cleanup");
  const list=await api("GET",`/accounts/${acct}/d1/database?per_page=100`);const miss0=[...PROTECTED_DBS].filter(u=>!list.some(d=>d.uuid===u));if(miss0.length)die("protected database(s) missing before cleanup: "+miss0.join(", "));
  const info=await api("GET",`/accounts/${acct}/d1/database/${state.dbUuid}`);if(info.name!==DBNAME||info.uuid!==state.dbUuid)die(`database record is ${info.name}/${info.uuid}, expected exactly ${DBNAME}/${state.dbUuid}`);
  if(await api("GET",A,undefined,{ok404:true})===null)die(`Worker ${WORKER} not found; nothing to delete there. Stopping so the state can be reviewed`);
  const set=await api("GET",A+"/settings");const d1b=(set.bindings||[]).find(b=>b.type==="d1");if(!d1b||d1b.id!==state.dbUuid)die("the Worker's D1 binding is not the recorded throwaway database; refusing");
  const act=await activeOf();if(act!==state.v1)die(`the Worker's active version ${act} is not the recorded final state ${state.v1}; refusing`);
  ev("cleanup_revalidated",{account:"recorded=given",worker:WORKER,database:DBNAME,uuid:state.dbUuid,activeVersion:act,productionActive:PROD_VERSION,protectedDatabases:5});
  say(`Revalidated. About to delete ONLY: Worker ${WORKER} and D1 database ${DBNAME} (${state.dbUuid}). No force flag is used: if Cloudflare refuses, nothing else is deleted and force deletion would need separate explicit approval.`);
  await confirm(`DELETE ${WORKER} ${DBNAME} ${state.dbUuid.slice(0,8)}`);
  await api("DELETE",A);await api("DELETE",`/accounts/${acct}/d1/database/${state.dbUuid}`);
  const wGone=(await api("GET",A,undefined,{ok404:true}))===null,dGone=(await api("GET",`/accounts/${acct}/d1/database/${state.dbUuid}`,undefined,{ok404:true}))===null;
  const list2=await api("GET",`/accounts/${acct}/d1/database?per_page=100`);const have=new Set(list2.map(d=>d.uuid));const missing=[...PROTECTED_DBS].filter(u=>!have.has(u));
  const prod=await prodCheck();const res={utc:now(),workerDeleted:wGone,databaseDeleted:dGone,protectedDatabasesMissing:missing,productionWorker:prod};
  writeFileSync(join(E,"cleanup-evidence.json"),JSON.stringify(res,null,2));console.log(JSON.stringify(res,null,2));
  if(!wGone||!dGone||missing.length||!prod.readable||!prod.unchanged)die("cleanup verification failed; see cleanup-evidence.json");
  console.log("CLEANUP VERIFIED. Revoke the temporary API token now and clear CF_API_TOKEN.");process.exit(0);}

say(`T1C rehearsal on Worker ${WORKER} and database ${DBNAME} (new, throwaway). Nothing else will be touched.`);
await confirm(`RUN T1C ${WORKER} ${DBNAME}`);
if(state.acct&&state.acct!==acct)die("this folder holds a rehearsal for a different account id; use a new empty folder");state.acct=acct;save();
const prod0=await prodRequire("before any change");if(!state.prodBefore)state.prodBefore=prod0;save();ev("production_read_only_before",prod0);
const snap=async(folder,name,saltFrom)=>{rmSync(folder,{recursive:true,force:true});const r=await run("snapshot.mjs",["take",acct,WORKER,folder,...(saltFrom?[saltFrom]:[])],{name});
  const unavailable=f=>{try{const j=JSON.parse(readFileSync(join(folder,f+".json"),"utf8"));return !j||(typeof j==="object"&&!Array.isArray(j)&&"unavailable" in j);}catch{return true;}};   // snapshot.mjs exits 0 when an endpoint is unavailable; only domains.json may be (recorded, owner checks it in the dashboard)
  const bad=["settings","schedules","subdomain","secret_names","deployments","active_version"].filter(unavailable);
  if(r.code!==0||bad.length){rmSync(folder,{recursive:true,force:true});die(`snapshot ${folder} failed (exit ${r.code}${bad.length?"; unavailable or unreadable: "+bad.join(", "):""}); nothing is compared and no earlier files are reused`);}return r;};

await phase("preflight",async()=>{   // runs once, before anything exists
  const w=await api("GET",A,undefined,{ok404:true});if(w!==null)die(`a Worker named ${WORKER} already exists; this tool only creates it, it never reuses or overwrites one`);
  const list=await api("GET",`/accounts/${acct}/d1/database?per_page=100`);if(list.some(d=>d.name===DBNAME))die(`a database named ${DBNAME} already exists; refusing`);
  const missing=[...PROTECTED_DBS].filter(u=>!list.some(d=>d.uuid===u));say(`  existing databases: ${list.length}; protected ones present: ${PROTECTED_DBS.size-missing.length}/5`);
  if(missing.length)die(`protected database(s) not found in this account: ${missing.join(", ")}. This is not the expected account or the token cannot see them; nothing was changed`);
  const sub=await api("GET",`/accounts/${acct}/workers/subdomain`);if(!sub||!/^[a-z0-9-]+$/.test(sub.subdomain||""))die("the account has no usable workers.dev subdomain; create it once in the dashboard (Workers & Pages) and run again");
  state.subdomain=sub.subdomain;state.protectedPresent=5;save();accept("C1-names-and-protection",true,`Worker and database names are free; all 5/5 protected databases present; production ${PROD_WORKER} active ${prod0.active} equals the approved baseline`);});
// reconciliation on every start after preflight: actual identities must match what this folder recorded; anything ambiguous stops with no change
{const list=await api("GET",`/accounts/${acct}/d1/database?per_page=100`);const miss=[...PROTECTED_DBS].filter(u=>!list.some(d=>d.uuid===u));if(miss.length)die("protected database(s) missing: "+miss.join(", "));
 const named=list.filter(d=>d.name===DBNAME);
 if(!state.dbUuid&&named.length)die(`a database named ${DBNAME} exists but this folder has no record of creating it (an earlier run may have been interrupted during creation). Stopping with no change; ChatGPT must review`);
 if(state.dbUuid&&!(named.length===1&&named[0].uuid===state.dbUuid))die(`recorded database ${state.dbUuid} does not match the account's ${DBNAME} (${named.map(d=>d.uuid).join(",")||"none"}); stopping with no change`);
 const w=await api("GET",A,undefined,{ok404:true});if(!state.workerCreated&&w!==null)die(`Worker ${WORKER} exists but this folder has no record of creating it; stopping with no change`);if(state.workerCreated&&w===null)die(`Worker ${WORKER} is recorded as created but not found; stopping with no change`);
 if(state.dbUuid)ev("reconciled",{database:state.dbUuid,workerExists:w!==null,phases:Object.keys(state.done)});}

await phase("create",async()=>{   // resumable: every step is skipped when its result is already recorded, so a re-run never creates a second database or Worker
  if(!state.dbUuid){const db=await api("POST",`/accounts/${acct}/d1/database`,{name:DBNAME});const uuid=db.uuid;
    if(!uuid||PROTECTED_DBS.has(uuid))die("the created database has no UUID or a protected UUID; stopping before any further change");state.dbUuid=uuid;save();ev("database_created",{name:DBNAME,uuid});}
  const uuid=state.dbUuid;if(PROTECTED_DBS.has(uuid))die("recorded database UUID is protected");const info=await api("GET",`/accounts/${acct}/d1/database/${uuid}`);if(info.name!==DBNAME||info.uuid!==uuid)die("database record does not match the expected name and UUID");say(`  database ${DBNAME} ${uuid}`);
  if(!state.recordSeeded){await d1q(uuid,"CREATE TABLE t1c_record(id INTEGER PRIMARY KEY, v TEXT NOT NULL)");await d1q(uuid,"INSERT INTO t1c_record(id,v) VALUES(1,'t1c-original')");state.recordSeeded=true;save();}
  const row=await d1q(uuid,"SELECT v FROM t1c_record WHERE id=1");if(!row.length||row[0].v!=="t1c-original")die("test record not readable after insert");
  mkdirSync("t1c-bundles",{recursive:true});for(const l of["v1","v2"])writeFileSync(`t1c-bundles/${l}.mjs`,workerCode(l));
  if(!state.workerCreated){const meta={main_module:"worker.single.mjs",compatibility_date:"2026-11-30",bindings:[{type:"plain_text",name:"PLAIN",text:"hello"},{type:"secret_text",name:"DUMMY",text:"t1c-dummy-"+createHash("sha256").update(String(Date.now())).digest("hex").slice(0,12)},{type:"d1",name:"DB",id:uuid}]};
    const fd=new FormData();fd.append("metadata",new Blob([JSON.stringify(meta)],{type:"application/json"}),"metadata.json");fd.append("worker.single.mjs",new Blob([readFileSync("t1c-bundles/v1.mjs")],{type:"application/javascript+module"}),"worker.single.mjs");
    await api("PUT",A,fd,{multipart:true});state.workerCreated=true;save();ev("worker_created",{name:WORKER});}
  await api("POST",A+"/subdomain",{enabled:true,previews_enabled:false});await setCron("0 3 * * *");
  const v1=await activeOf();if(!v1)die("after creation the Worker has no single active version at 100%");if(!state.v1)state.v1=v1;state.baseCron="0 3 * * *";save();say("  Worker ready, V1 "+state.v1);});
RTURL=TESTMODE&&process.env.QUORUM_TEST_RUNTIME_URL?process.env.QUORUM_TEST_RUNTIME_URL:`https://${WORKER}.${state.subdomain}.workers.dev`;

await phase("baseline",async()=>{
  const r=await pollRuntime("baseline-v1",full("v1"));if(!r.ok)die("the baseline runtime did not return the expected V1 response; the throwaway Worker is left in place for review");
  state.baselineRuntime=r.attempts.length;const cron=await schedulesOf();const live=await api("GET",A+"/settings");const types=(live.bindings||[]).map(b=>b.type).sort().join(",");
  const rec=await d1q(state.dbUuid,"SELECT v FROM t1c_record WHERE id=1");
  accept("C2-baseline-v1",types==="d1,plain_text,secret_text"&&cron.join()==="0 3 * * *"&&rec[0]?.v==="t1c-original",`bindings ${types}; cron ${cron.join()}; runtime ${full("v1")}; test record intact`);
  await snap("t1c-before","01-snapshot-before");});

const DRIFT="*/10 * * * *",BASE_CRON="0 3 * * *";
const liveState=async()=>{const vr=await api("GET",A+"/versions");return {active:await activeOf(),cron:(await schedulesOf()).join("|"),versions:(vr.items||vr).length};};
const eqS=(a,b)=>a.active===b.active&&a.cron===b.cron&&a.versions===b.versions;
const step=async(cy,name,pre,post,act,verify=async()=>{})=>{   // every step is checked against the REAL state before and after; an interrupted step is only repeated when nothing took effect
  if(cy.steps[name])return;const Lv=await liveState();let doAct=true;
  if(cy.inflight===name){if(eqS(Lv,post)&&!eqS(pre,post))doAct=false;else if(!eqS(Lv,pre))die(`reconciliation ambiguous at ${cy.tag}/${name}: live state ${JSON.stringify(Lv)} matches neither the pre-state ${JSON.stringify(pre)} nor the post-state ${JSON.stringify(post)}. Stopping with no change`);
    ev("reconcile_step",{cycle:cy.tag,step:name,decision:doAct?"nothing took effect: repeating the step":"already applied: verifying only"});}
  else if(!eqS(Lv,pre))die(`before ${cy.tag}/${name} the live state ${JSON.stringify(Lv)} is not the expected ${JSON.stringify(pre)}. Stopping with no change`);
  cy.inflight=name;save();if(doAct)await act();await verify(!doAct);cy.steps[name]=true;cy.inflight=null;save();};
const cycle=async(n,{drift})=>{
  const tag=`cycle${n}`;state.cy=state.cy||{};if(!state.cy[tag]){const Lv=await liveState();state.cy[tag]={tag,steps:{},inflight:null,n:Lv.versions};save();}
  const cy=state.cy[tag],V1=state.v1,before="t1c-before",N=cy.n,X=drift?DRIFT:BASE_CRON,S=(active,cron,versions)=>({active,cron,versions});
  const tool=(flag,vid,word,name)=>run("deploy-inherit.mjs",[acct,WORKER,"t1c-bundles/v2.mjs",join(before,"settings.json"),flag,...(vid?[vid]:[])],{stdin:`${word}\n`,name});
  const cmpDiffs=r=>(r.out.match(/^DIFFERS\s+(\S+)/gm)||[]).map(x=>x.split(/\s+/)[1]);
  await step(cy,"upload",S(V1,BASE_CRON,N),S(V1,BASE_CRON,N+1),async()=>{rmSync(`upload-evidence-${WORKER}.json`,{force:true});const up=await tool("--apply",null,`UPLOAD ${WORKER}`,`${tag}-02-apply`);if(up.code!==0)die(`${tag}: upload failed`);},
    async skipped=>{if(!existsSync(`upload-evidence-${WORKER}.json`))die(`${tag}: a new version exists but there is no upload evidence for it; stopping`);const evid=JSON.parse(readFileSync(`upload-evidence-${WORKER}.json`,"utf8"));const vr=await api("GET",A+"/versions");if(!(vr.items||vr).some(v=>v.id===evid.versionId))die(`${tag}: upload evidence names a version that is not in the Worker's list; stopping`);
      cy.V2=evid.versionId;writeFileSync(join(E,`upload-evidence-${tag}.json`),JSON.stringify(evid,null,2));const a=await activeOf();accept(`C3-${tag}-upload-not-live`,a===V1,`uploaded version ${cy.V2} (number ${evid.number}); active is still ${a}${skipped?" (reconciled after an interruption)":""}`);});
  await step(cy,"deploy",S(V1,BASE_CRON,N+1),S(cy.V2,BASE_CRON,N+1),async()=>{const dp=await tool("--deploy",cy.V2,`DEPLOY ${WORKER} ${cy.V2.slice(0,8)}`,`${tag}-03-deploy`);if(dp.code!==0)die(`${tag}: activation failed`);cy.dpMs=dp.ms;},
    async()=>{const act=await activeOf();const rt=await pollRuntime(`${tag}-activation-v2`,full("v2"));accept(`C4-${tag}-activation`,act===cy.V2&&rt.ok,`active ${act} at 100%; runtime HTTP 200 exact v2 response after ${rt.attempts.length} attempt(s); deployment verification ${cy.dpMs??"n/a (reconciled)"} ms`);});
  const AFTER=S(cy.V2,BASE_CRON,N+1);
  await step(cy,"snap_after",AFTER,AFTER,async()=>{await snap(`t1c-${tag}-after`,`${tag}-04-snapshot-after`,before);const c1=await run("snapshot.mjs",["compare",before,`t1c-${tag}-after`,"--expect-active",cy.V2],{name:`${tag}-05-compare-after`});accept(`C5-${tag}-compare-after`,same(c1)&&/ACTIVE VERSION is the expected/.test(c1.out),`compare before/after: ${sameNote(c1)}`);});
  if(drift){
    await step(cy,"drift",AFTER,S(cy.V2,DRIFT,N+1),async()=>{await setCron(DRIFT);ev("cron_drift_introduced",{cron:DRIFT});});
    await step(cy,"snap_drift",S(cy.V2,DRIFT,N+1),S(cy.V2,DRIFT,N+1),async()=>{await snap(`t1c-${tag}-drift`,`${tag}-06-snapshot-drift`,before);const cd=await run("snapshot.mjs",["compare",before,`t1c-${tag}-drift`,"--expect-active",cy.V2],{name:`${tag}-07-compare-drift`});
      const d=cmpDiffs(cd);accept(`C6-${tag}-drift-detected`,cd.code===1&&d.join()==="schedules.json",`drift active ${cy.V2}; compare exit ${cd.code}; differing files ${d.join()||"none"}`);});}
  await step(cy,"rollback",S(cy.V2,X,N+1),S(V1,X,N+1),async()=>{const rb=await tool("--rollback",V1,`ROLLBACK ${WORKER} ${V1.slice(0,8)}`,`${tag}-08-rollback`);if(rb.code!==0)die(`${tag}: rollback failed`);cy.rbMs=rb.ms;},
    async()=>{const a=await activeOf();const rt=await pollRuntime(`${tag}-rollback-v1`,full("v1"));accept(`C7-${tag}-rollback`,a===V1&&rt.ok,`active ${a} at 100%; runtime HTTP 200 exact v1 response after ${rt.attempts.length} attempt(s); rollback verification ${cy.rbMs??"n/a (reconciled)"} ms`);});
  await step(cy,"snap_rolledback",S(V1,X,N+1),S(V1,X,N+1),async()=>{await snap(`t1c-${tag}-rolledback`,`${tag}-09-snapshot-rolledback`,before);const cr=await run("snapshot.mjs",["compare",before,`t1c-${tag}-rolledback`,"--expect-active",V1],{name:`${tag}-10-compare-rolledback`});
    if(drift){const d=cmpDiffs(cr),cronNow=(await schedulesOf()).join();accept(`C8-${tag}-rollback-with-drift`,cronNow===DRIFT&&cr.code===1&&d.join()==="schedules.json"&&/ACTIVE VERSION is the expected/.test(cr.out),`rolled back with the drift present: runtime restored to v1 while cron is still ${cronNow}; only schedules.json differs; active ${V1}`);}
    else accept(`C8-${tag}-compare-rolledback`,same(cr)&&/ACTIVE VERSION is the expected/.test(cr.out),`compare before/rolled-back: ${sameNote(cr)}`);});
  if(drift)await step(cy,"restore_cron",S(V1,DRIFT,N+1),S(V1,BASE_CRON,N+1),async()=>{await setCron(BASE_CRON);ev("cron_restored_via_api",{cron:BASE_CRON});},async()=>{const a=await activeOf();accept("C9-cron-restored-independently",a===V1,`cron restored with PUT /schedules; the active version stayed ${a}`);});
  await step(cy,"snap_final",S(V1,BASE_CRON,N+1),S(V1,BASE_CRON,N+1),async()=>{await snap(`t1c-${tag}-final`,`${tag}-11-snapshot-final`,before);const cf=await run("snapshot.mjs",["compare",before,`t1c-${tag}-final`,"--expect-active",V1],{name:`${tag}-12-compare-final`});accept(`C10-${tag}-final-compare`,same(cf)&&/ACTIVE VERSION is the expected/.test(cf.out),`final compare: ${sameNote(cf)}`);});
  state.propagation=state.propagation||{};state.propagation[tag]={deploy_verification_ms:cy.dpMs??null,rollback_verification_ms:cy.rbMs??null,runtime_attempts:events.filter(e=>e.type==="runtime_attempt"&&String(e.label).startsWith(tag)).length};save();};
await phase("cycle1",()=>cycle(1,{drift:false}));
await phase("cycle2",()=>cycle(2,{drift:true}));
await phase("final",async()=>{
  const r=await pollRuntime("final-v1",full("v1"));const rt2=await pollRuntime("final-v1-second",full("v1"));const rec=await d1q(state.dbUuid,"SELECT v FROM t1c_record WHERE id=1");const Lv=await liveState();
  accept("C11-final-state",r.ok&&rt2.ok&&rec.length===1&&rec[0].v==="t1c-original"&&Lv.cron===BASE_CRON&&Lv.active===state.v1,`runtime v1 confirmed twice (HTTP 200, exact); test record intact; cron ${Lv.cron}; active ${Lv.active}`);
  state.final={utc:now(),live:Lv,record:rec[0]?rec[0].v:null};
  const att=events.filter(e=>e.type==="runtime_attempt");accept("C12-propagation-recorded",att.length>=7&&Object.keys(state.propagation||{}).length===2,`${att.length} runtime attempts recorded (persisted across restarts) with elapsed times in events.jsonl; per-cycle summary in t1c-state.json`);
  const after=await prodCheck();state.prodAfter=after;save();ev("production_read_only_after",after);
  accept("C13-production-unchanged",after.readable&&after.unchanged&&state.prodBefore.active===after.active,after.readable?`production active ${after.active} before and after (read-only)`:"production Worker not readable: cannot verify, treated as failure");});
await phase("archive",async()=>{
  const files=[];const add=(p,n)=>files.push([n,readFileSync(p)]);
  files.push(["T1C-ACCEPTANCE.json",Buffer.from(JSON.stringify(state.acceptance,null,2))],["final-state.json",Buffer.from(JSON.stringify({account:"recorded",worker:WORKER,database:DBNAME,databaseUuid:state.dbUuid,v1:state.v1,final:state.final,productionBefore:state.prodBefore,productionAfter:state.prodAfter,propagation:state.propagation,cycles:state.cy,note:"C14 (archive hash) is recorded outside the archive in t1c-evidence.zip.sha256 and T1C-ACCEPTANCE-FINAL.json"},null,2))]);
  for(const f of walk(E))add(f,"t1c-evidence/"+relative(E,f).replace(/\\/g,"/"));
  for(const d of readdirSync(".").filter(d=>/^t1c-(before|cycle)/.test(d)&&statSync(d).isDirectory()))for(const f of walk(d))if(!f.endsWith(".salt"))add(f,"snapshots/"+relative(".",f).replace(/\\/g,"/"));
  for(const f of readdirSync(".").filter(f=>f.startsWith("upload-evidence-")))add(f,"upload-evidence/"+f);
  const st={...state};delete st.done;files.push(["t1c-state.json",Buffer.from(JSON.stringify(st,null,2))]);
  const bad=files.filter(([n,b])=>b.includes(TOKEN)||/\.salt$/.test(n));if(bad.length)die("sanitisation check failed for "+bad.map(x=>x[0]).join(", "));
  const man=files.map(([n,b])=>createHash("sha256").update(b).digest("hex")+"  "+n).join("\n")+"\n";files.push(["MANIFEST.sha256",Buffer.from(man)]);
  makeZip(files,"t1c-evidence.zip");const zh=createHash("sha256").update(readFileSync("t1c-evidence.zip")).digest("hex");
  writeFileSync("t1c-evidence.zip.sha256",`${zh}  t1c-evidence.zip\n`);state.zipSha256=zh;
  accept("C14-sanitised-archive",true,`t1c-evidence.zip ${files.length} files; its SHA-256 ${zh} is recorded OUTSIDE the archive (t1c-evidence.zip.sha256); no token and no .salt`);
  writeFileSync("T1C-ACCEPTANCE-FINAL.json",JSON.stringify({archiveSha256:zh,acceptance:state.acceptance},null,2));});
const acc=state.acceptance;writeFileSync("T1C-ACCEPTANCE.json",JSON.stringify(acc,null,2));
console.log("\nT1C RESULT: "+Object.values(acc).filter(a=>a.ok).length+"/"+Object.keys(acc).length+" acceptance checks passed.\nArchive SHA-256 (also in t1c-evidence.zip.sha256): "+state.zipSha256+"\nSTOPPED BEFORE CLEANUP. Send t1c-evidence.zip, t1c-evidence.zip.sha256, T1C-ACCEPTANCE-FINAL.json and the console output to ChatGPT for review. Do NOT delete anything yet.\nAfter the review confirms: node t1c.mjs "+acct+" cleanup");