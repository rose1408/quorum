// Quorum T1C: supplemental rehearsal on NEW throwaway resources. Closes T1B criteria 6 and 9 (two upload/activate/rollback cycles with every propagation attempt recorded; a rollback while cron drift is present; separate cron restoration).
// usage (Windows CMD or any shell; Node 20+; the kit folder must contain deploy-inherit.mjs and snapshot.mjs next to this file):
//   set CF_API_TOKEN=...        (short-lived token for the throwaway account scope; never printed, written or sent anywhere except the official Cloudflare API)
//   node t1c.mjs <accountId> run        creates the two throwaway resources, runs the whole rehearsal, writes t1c-evidence.zip, STOPS before cleanup
//   node t1c.mjs <accountId> cleanup    only after independent evidence review; asks for an explicit typed confirmation, deletes ONLY the two throwaway resources
// Safety: exact names only (Worker quorum-t1c-test, database quorum-t1c-test-db), the five existing database UUIDs and the production Worker are protected; every mutation is preceded by the checks. Only a LOCAL mock (QUORUM_TEST_API_BASE=http://127.0.0.1:<port>) may replace the official API.
import {readFileSync,writeFileSync,mkdirSync,existsSync,readdirSync,statSync,appendFileSync,rmSync} from "node:fs";
import {join,dirname,relative} from "node:path";import {fileURLToPath} from "node:url";import {spawn} from "node:child_process";
import {createInterface} from "node:readline/promises";import {createHash} from "node:crypto";import {deflateRawSync} from "node:zlib";
const HERE=dirname(fileURLToPath(import.meta.url));
const WORKER="quorum-t1c-test",DBNAME="quorum-t1c-test-db",PROD_WORKER="quorum-ai",PROD_VERSION="43b343b6-dd9e-4c16-a169-25a7a839e200";
const PROTECTED_DBS=new Set(["fd1c8249-14f6-4782-87ab-01621c40c6e7","30ae81ab-b3e4-4495-886b-4940079ba778","3b21620c-a575-4820-a8c1-f1d271a095c5","f1aabc02-5767-4b88-be14-25677092e369","2efc1b10-91b4-486a-abbc-2f878fcd8ab2"]);
const [acct,cmd]=process.argv.slice(2),TOKEN=process.env.CF_API_TOKEN,TESTBASE=process.env.QUORUM_TEST_API_BASE,OFFICIAL="https://api.cloudflare.com/client/v4";
const POLL=Math.min(5000,Math.max(10,Number(process.env.QUORUM_POLL_MS)||5000)),RT_TRIES=Math.max(1,Number(process.env.QUORUM_RT_TRIES)||48);
const E=process.env.QUORUM_T1C_DIR||"t1c-evidence",STATE="t1c-state.json";
const die=m=>{console.error("STOP: "+m);ev("stop",{reason:m});process.exit(1);};
const sleep=ms=>new Promise(r=>setTimeout(r,ms));const now=()=>new Date().toISOString();
const redact=t=>{let s=String(t);if(TOKEN)s=s.split(TOKEN).join("[token]");return s;};
mkdirSync(join(E,"logs"),{recursive:true});
const events=[];function ev(type,data={}){const r={utc:now(),type,...data};events.push(r);try{appendFileSync(join(E,"events.jsonl"),redact(JSON.stringify(r))+"\n");}catch{}return r;}
const say=m=>console.log(redact(m));
if(!/^[0-9a-f]{32}$/.test(acct||""))die("usage: node t1c.mjs <accountId: 32 hex characters> run|cleanup");
if(!["run","cleanup"].includes(cmd))die("second argument must be run or cleanup");
if(!TOKEN)die("set CF_API_TOKEN in this window first");
if(TESTBASE&&!/^http:\/\/127\.0\.0\.1:\d+$/.test(TESTBASE))die("QUORUM_TEST_API_BASE may only be http://127.0.0.1:<port> (a local mock)");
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
  p.on("close",code=>{out=redact(out);writeFileSync(join(E,"logs",name+".txt"),`# ${script} ${args.join(" ")}\n# exit ${code}  elapsed_ms ${Date.now()-t0}\n${out}`);ev("command",{name,script,exit:code,elapsed_ms:Date.now()-t0});res({code,out,ms:Date.now()-t0});});});}
// ---- runtime
const workerCode=l=>`export default{async fetch(req,env){let rec="missing";try{const r=await env.DB.prepare("select v from t1c_record where id=1").first();rec=r?r.v:"none";}catch(e){rec="error";}return new Response("${l} | secret "+(env.DUMMY?"present":"missing")+" | plain="+env.PLAIN+" | d1 "+(env.DB?"bound":"missing")+" | record="+rec);}};\n`;
const full=l=>`${l} | secret present | plain=hello | d1 bound | record=t1c-original`;
let RTURL=null;
const pollRuntime=async(label,expect)=>{const t0=Date.now(),attempts=[];for(let i=1;i<=RT_TRIES;i++){let status=null,body="";try{const r=await fetch(RTURL,{signal:AbortSignal.timeout(15000)});status=r.status;body=(await r.text()).slice(0,160);}catch(e){body="fetch error "+String(e.message).slice(0,60);}
  const hit=body===expect;attempts.push({attempt:i,elapsed_ms:Date.now()-t0,status,response:body,match:hit});ev("runtime_attempt",{label,attempt:i,elapsed_ms:Date.now()-t0,status,response:body,match:hit});if(hit){say(`  runtime ${label}: matched after ${i} attempt(s), ${Date.now()-t0} ms`);return {ok:true,attempts};}await sleep(POLL);}
  say(`  runtime ${label}: NOT matched in ${RT_TRIES} attempts`);return {ok:false,attempts};};
// compare exit 0 = IDENTICAL. Exit 2 is accepted ONLY when the single unverified item is domains.json (its endpoint is unavailable on some accounts; the T1 package already allows that) and it is recorded as such, never silently.
const same=r=>r.code===0||(r.code===2&&(r.out.match(/^UNVERIFIED\s+(\S+)/gm)||[]).map(x=>x.split(/\s+/)[1]).join()==="domains.json"&&!/^(DIFFERS|MISSING|KEY MISMATCH)/m.test(r.out));
const sameNote=r=>r.code===0?"IDENTICAL":"IDENTICAL except domains.json UNVERIFIED (endpoint unavailable; verify custom domains in the dashboard)";
const prodCheck=async()=>{try{const v=await activeOf(PROD_WORKER);return {readable:true,active:v,unchanged:v===PROD_VERSION};}catch(e){return {readable:false};}};
const accept=(id,ok,detail)=>{state.acceptance=state.acceptance||{};state.acceptance[id]={ok,detail,utc:now()};save();ev("acceptance",{id,ok,detail});say(`  ${ok?"PASS":"FAIL"} ${id}: ${detail}`);if(!ok)die("acceptance check "+id+" failed; resources are left in place for review (nothing is deleted automatically)");};
const phase=async(name,fn)=>{if(state.done[name])return say(`phase ${name}: already done`);say(`\n== phase ${name}`);ev("phase_start",{name});await fn();state.done[name]=true;save();ev("phase_done",{name});};
// ---- zip (store-less deflate, no dependencies)
const crcT=(()=>{const t=[];for(let n=0;n<256;n++){let c=n;for(let k=0;k<8;k++)c=c&1?0xEDB88320^(c>>>1):c>>>1;t[n]=c>>>0;}return t;})();
const crc32=b=>{let c=0xFFFFFFFF;for(const x of b)c=crcT[(c^x)&255]^(c>>>8);return(c^0xFFFFFFFF)>>>0;};
function makeZip(files,out){const chunks=[],cd=[];let off=0;for(const[name,buf]of files){const nb=Buffer.from(name),d=deflateRawSync(buf),crc=crc32(buf);const h=Buffer.alloc(30);h.writeUInt32LE(0x04034b50,0);h.writeUInt16LE(20,4);h.writeUInt16LE(0x0800,6);h.writeUInt16LE(8,8);h.writeUInt32LE(0x58210000,10);h.writeUInt32LE(crc,14);h.writeUInt32LE(d.length,18);h.writeUInt32LE(buf.length,22);h.writeUInt16LE(nb.length,26);
  chunks.push(h,nb,d);const c=Buffer.alloc(46);c.writeUInt32LE(0x02014b50,0);c.writeUInt16LE(20,4);c.writeUInt16LE(20,6);c.writeUInt16LE(0x0800,8);c.writeUInt16LE(8,10);c.writeUInt32LE(0x58210000,12);c.writeUInt32LE(crc,16);c.writeUInt32LE(d.length,20);c.writeUInt32LE(buf.length,24);c.writeUInt16LE(nb.length,28);c.writeUInt32LE(off,42);cd.push(c,nb);off+=30+nb.length+d.length;}
  const cdb=Buffer.concat(cd),e=Buffer.alloc(22);e.writeUInt32LE(0x06054b50,0);e.writeUInt16LE(files.length,8);e.writeUInt16LE(files.length,10);e.writeUInt32LE(cdb.length,12);e.writeUInt32LE(off,16);writeFileSync(out,Buffer.concat([...chunks,cdb,e]));}
const walk=(d,base=d)=>readdirSync(d).flatMap(f=>{const p=join(d,f);return statSync(p).isDirectory()?walk(p,base):[p];});

// ================================================================== cleanup
if(cmd==="cleanup"){
  if(!state.done.archive||!state.dbUuid)die("no finished rehearsal state here: run `node t1c.mjs <acct> run` first, in this folder, and have its evidence reviewed");
  if(PROTECTED_DBS.has(state.dbUuid))die("the recorded database UUID is a protected production-account database");
  const info=await api("GET",`/accounts/${acct}/d1/database/${state.dbUuid}`);
  if(info.name!==DBNAME||info.uuid!==state.dbUuid)die(`database record is ${info.name}/${info.uuid}, expected exactly ${DBNAME}/${state.dbUuid}`);
  say(`About to delete ONLY: Worker ${WORKER} and D1 database ${DBNAME} (${state.dbUuid}).`);
  await confirm(`DELETE ${WORKER} ${DBNAME} ${state.dbUuid.slice(0,8)}`);
  await api("DELETE",A+"?force=true");await api("DELETE",`/accounts/${acct}/d1/database/${state.dbUuid}`);
  const wGone=(await api("GET",A,undefined,{ok404:true}))===null,dGone=(await api("GET",`/accounts/${acct}/d1/database/${state.dbUuid}`,undefined,{ok404:true}))===null;
  const list=await api("GET",`/accounts/${acct}/d1/database?per_page=100`);const have=new Set(list.map(d=>d.uuid));const missing=[...PROTECTED_DBS].filter(u=>!have.has(u));
  const prod=await prodCheck();const res={utc:now(),workerDeleted:wGone,databaseDeleted:dGone,protectedDatabasesMissing:missing,productionWorker:prod};
  writeFileSync(join(E,"cleanup-evidence.json"),JSON.stringify(res,null,2));console.log(JSON.stringify(res,null,2));
  if(!wGone||!dGone||missing.length||(prod.readable&&!prod.unchanged))die("cleanup verification failed; see cleanup-evidence.json");
  console.log("CLEANUP VERIFIED. Revoke the temporary API token now and clear CF_API_TOKEN.");process.exit(0);}

// ================================================================== run
say(`T1C rehearsal on Worker ${WORKER} and database ${DBNAME} (new, throwaway). Nothing else will be touched.`);
await confirm(`RUN T1C ${WORKER} ${DBNAME}`);
state.prodBefore=state.prodBefore||await prodCheck();save();ev("production_read_only_before",state.prodBefore);

await phase("preflight",async()=>{   // runs once, before anything exists

  const w=await api("GET",A,undefined,{ok404:true});if(w!==null)die(`a Worker named ${WORKER} already exists; this tool only creates it, it never reuses or overwrites one`);
  const list=await api("GET",`/accounts/${acct}/d1/database?per_page=100`);if(list.some(d=>d.name===DBNAME))die(`a database named ${DBNAME} already exists; refusing`);
  const missing=[...PROTECTED_DBS].filter(u=>!list.some(d=>d.uuid===u));say(`  existing databases: ${list.length}; protected ones present: ${PROTECTED_DBS.size-missing.length}/5`);
  const sub=await api("GET",`/accounts/${acct}/workers/subdomain`);if(!sub||!sub.subdomain)die("the account has no workers.dev subdomain; create it once in the dashboard (Workers & Pages) and run again");
  state.subdomain=sub.subdomain;state.protectedPresent=PROTECTED_DBS.size-missing.length;save();accept("C1-names-and-protection",true,`Worker and database names are free; ${state.protectedPresent}/5 protected databases present`);});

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
RTURL=process.env.QUORUM_TEST_RUNTIME_URL||`https://${WORKER}.${state.subdomain}.workers.dev`;

await phase("baseline",async()=>{
  const r=await pollRuntime("baseline-v1",full("v1"));if(!r.ok)die("the baseline runtime did not return the expected V1 response; the throwaway Worker is left in place for review");
  state.baselineRuntime=r.attempts.length;const cron=await schedulesOf();const live=await api("GET",A+"/settings");const types=(live.bindings||[]).map(b=>b.type).sort().join(",");
  const rec=await d1q(state.dbUuid,"SELECT v FROM t1c_record WHERE id=1");
  accept("C2-baseline-v1",types==="d1,plain_text,secret_text"&&cron.join()==="0 3 * * *"&&rec[0]?.v==="t1c-original",`bindings ${types}; cron ${cron.join()}; runtime ${full("v1")}; test record intact`);
  const s=await run("snapshot.mjs",["take",acct,WORKER,"t1c-before"],{name:"01-snapshot-before"});if(s.code!==0)die("baseline snapshot failed");});

const cycle=async(n,{drift})=>{
  const tag=`cycle${n}`;const V1=state.v1;const before="t1c-before";
  const up=await run("deploy-inherit.mjs",[acct,WORKER,"t1c-bundles/v2.mjs",join(before,"settings.json"),"--apply"],{stdin:`UPLOAD ${WORKER}\n`,name:`${tag}-02-apply`});if(up.code!==0)die(`${tag}: upload failed`);
  const evid=JSON.parse(readFileSync(`upload-evidence-${WORKER}.json`,"utf8"));const V2=evid.versionId;writeFileSync(join(E,`upload-evidence-${tag}.json`),JSON.stringify(evid,null,2));
  const stillV1=await activeOf();accept(`C3-${tag}-upload-not-live`,stillV1===V1,`uploaded version ${V2} (number ${evid.number}); active is still ${stillV1}`);
  const t0=Date.now();const dp=await run("deploy-inherit.mjs",[acct,WORKER,"t1c-bundles/v2.mjs",join(before,"settings.json"),"--deploy",V2],{stdin:`DEPLOY ${WORKER} ${V2.slice(0,8)}\n`,name:`${tag}-03-deploy`});if(dp.code!==0)die(`${tag}: activation failed`);
  const act=await activeOf();const rt=await pollRuntime(`${tag}-activation-v2`,full("v2"));
  accept(`C4-${tag}-activation`,act===V2&&rt.ok,`active ${act} at 100%; runtime v2 matched after ${rt.attempts.length} attempt(s); deployment verification took ${dp.ms} ms`);
  await run("snapshot.mjs",["take",acct,WORKER,`t1c-${tag}-after`,before],{name:`${tag}-04-snapshot-after`});
  const c1=await run("snapshot.mjs",["compare",before,`t1c-${tag}-after`,"--expect-active",V2],{name:`${tag}-05-compare-after`});accept(`C5-${tag}-compare-after`,same(c1)&&/ACTIVE VERSION is the expected/.test(c1.out),`compare before/after: ${sameNote(c1)}`);
  if(drift){await setCron("*/10 * * * *");ev("cron_drift_introduced",{cron:"*/10 * * * *"});
    await run("snapshot.mjs",["take",acct,WORKER,`t1c-${tag}-drift`,before],{name:`${tag}-06-snapshot-drift`});
    const cd=await run("snapshot.mjs",["compare",before,`t1c-${tag}-drift`,"--expect-active",V2],{name:`${tag}-07-compare-drift`});
    const diffs=(cd.out.match(/^DIFFERS\s+(\S+)/gm)||[]).map(x=>x.split(/\s+/)[1]);accept(`C6-${tag}-drift-detected`,cd.code===1&&diffs.join()==="schedules.json",`drift active ${V2}; compare exit ${cd.code}; differing files ${diffs.join()||"none"}`);}
  const rb=await run("deploy-inherit.mjs",[acct,WORKER,"t1c-bundles/v2.mjs",join(before,"settings.json"),"--rollback",V1],{stdin:`ROLLBACK ${WORKER} ${V1.slice(0,8)}\n`,name:`${tag}-08-rollback`});if(rb.code!==0)die(`${tag}: rollback failed`);
  const actR=await activeOf();const rtR=await pollRuntime(`${tag}-rollback-v1`,full("v1"));const cronNow=await schedulesOf();
  accept(`C7-${tag}-rollback`,actR===V1&&rtR.ok,`active ${actR} at 100%; runtime v1 matched after ${rtR.attempts.length} attempt(s); rollback verification took ${rb.ms} ms`);
  await run("snapshot.mjs",["take",acct,WORKER,`t1c-${tag}-rolledback`,before],{name:`${tag}-09-snapshot-rolledback`});
  const cr=await run("snapshot.mjs",["compare",before,`t1c-${tag}-rolledback`,"--expect-active",V1],{name:`${tag}-10-compare-rolledback`});
  if(drift){const diffs=(cr.out.match(/^DIFFERS\s+(\S+)/gm)||[]).map(x=>x.split(/\s+/)[1]);
    accept(`C8-${tag}-rollback-with-drift`,cronNow.join()==="*/10 * * * *"&&cr.code===1&&diffs.join()==="schedules.json"&&/ACTIVE VERSION is the expected/.test(cr.out),`rolled back with the drift present: runtime restored to v1 while cron is still ${cronNow.join()}; only schedules.json differs; active ${actR}`);
    await setCron("0 3 * * *");ev("cron_restored_via_api",{cron:"0 3 * * *"});
    const act2=await activeOf();accept("C9-cron-restored-independently",act2===V1,`cron restored with PUT /schedules; the active version stayed ${act2}`);}
  else accept(`C8-${tag}-compare-rolledback`,same(cr)&&/ACTIVE VERSION is the expected/.test(cr.out),`compare before/rolled-back: ${sameNote(cr)}`);
  await run("snapshot.mjs",["take",acct,WORKER,`t1c-${tag}-final`,before],{name:`${tag}-11-snapshot-final`});
  const cf=await run("snapshot.mjs",["compare",before,`t1c-${tag}-final`,"--expect-active",V1],{name:`${tag}-12-compare-final`});accept(`C10-${tag}-final-compare`,same(cf)&&/ACTIVE VERSION is the expected/.test(cf.out),`final compare: ${sameNote(cf)}`);
  const summary=events.filter(e=>e.type==="runtime_attempt"&&String(e.label).startsWith(tag));state.propagation=state.propagation||{};state.propagation[tag]={deploy_verification_ms:dp.ms,rollback_verification_ms:rb.ms,runtime_attempts:summary.length};save();};
await phase("cycle1",()=>cycle(1,{drift:false}));
await phase("cycle2",()=>cycle(2,{drift:true}));
await phase("final",async()=>{
  const r=await pollRuntime("final-v1",full("v1"));const rt2=await pollRuntime("final-v1-second",full("v1"));const rec=await d1q(state.dbUuid,"SELECT v FROM t1c_record WHERE id=1");const cron=await schedulesOf();
  accept("C11-final-state",r.ok&&rt2.ok&&rec.length===1&&rec[0].v==="t1c-original"&&cron.join()==="0 3 * * *",`runtime v1 confirmed twice; test record intact; cron ${cron.join()}`);
  const att=events.filter(e=>e.type==="runtime_attempt");accept("C12-propagation-recorded",att.length>=7&&Object.keys(state.propagation||{}).length===2,`${att.length} runtime attempts recorded with elapsed times in events.jsonl; per-cycle summary in t1c-state.json`);
  const after=await prodCheck();state.prodAfter=after;save();ev("production_read_only_after",after);
  accept("C13-production-unchanged",!(state.prodBefore.readable&&after.readable)||(state.prodBefore.unchanged&&after.unchanged&&state.prodBefore.active===after.active),state.prodBefore.readable&&after.readable?`production active ${after.active} before and after (read-only)`:"production Worker not readable with this token; ChatGPT verifies independently");});
await phase("archive",async()=>{
  const files=[];const add=(p,n)=>files.push([n,readFileSync(p)]);
  for(const f of walk(E))add(f,"t1c-evidence/"+relative(E,f).replace(/\\/g,"/"));
  for(const d of readdirSync(".").filter(d=>/^t1c-(before|cycle)/.test(d)&&statSync(d).isDirectory()))for(const f of walk(d))if(!f.endsWith(".salt"))add(f,"snapshots/"+relative(".",f).replace(/\\/g,"/"));
  for(const f of readdirSync(".").filter(f=>f.startsWith("upload-evidence-")))add(f,"upload-evidence/"+f);
  const st={...state};delete st.done;files.push(["t1c-state.json",Buffer.from(JSON.stringify(st,null,2))]);
  const bad=files.filter(([n,b])=>b.includes(TOKEN)||/\.salt$/.test(n));if(bad.length)die("sanitisation check failed for "+bad.map(x=>x[0]).join(", "));
  const man=files.map(([n,b])=>createHash("sha256").update(b).digest("hex")+"  "+n).join("\n")+"\n";files.push(["MANIFEST.sha256",Buffer.from(man)]);
  makeZip(files,"t1c-evidence.zip");const zh=createHash("sha256").update(readFileSync("t1c-evidence.zip")).digest("hex");
  accept("C14-sanitised-archive",true,`t1c-evidence.zip ${files.length} files, SHA-256 ${zh}; no token and no .salt`);});
const acc=state.acceptance;writeFileSync("T1C-ACCEPTANCE.json",JSON.stringify(acc,null,2));
console.log("\nT1C RESULT: "+Object.values(acc).filter(a=>a.ok).length+"/"+Object.keys(acc).length+" acceptance checks passed.\nSTOPPED BEFORE CLEANUP. Send t1c-evidence.zip (and the console output) to ChatGPT for review. Do NOT delete anything yet.\nAfter the review confirms: node t1c.mjs "+acct+" cleanup");
