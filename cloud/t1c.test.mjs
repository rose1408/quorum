// Tests for docs/owner-tools/t1c.mjs against a LOCAL mock of the Cloudflare API (Worker, D1, schedules, runtime). No network, no real token.
import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import {spawn} from "node:child_process";
import {mkdtempSync,readFileSync,existsSync,rmSync,readdirSync} from "node:fs";
import {tmpdir} from "node:os";
import {join,dirname} from "node:path";
import {fileURLToPath} from "node:url";
import {randomUUID} from "node:crypto";

const TOOLS=join(dirname(fileURLToPath(import.meta.url)),"..","docs","owner-tools");
const ACCT="b".repeat(32),W="quorum-t1c-test",DB="quorum-t1c-test-db",TOKEN="tok-TOPSECRET-t1c-999",PROD="43b343b6-dd9e-4c16-a169-25a7a839e200";
const PROT=["fd1c8249-14f6-4782-87ab-01621c40c6e7","30ae81ab-b3e4-4495-886b-4940079ba778","3b21620c-a575-4820-a8c1-f1d271a095c5","f1aabc02-5767-4b88-be14-25677092e369","2efc1b10-91b4-486a-abbc-2f878fcd8ab2"];
const FRESH=n=>n;const RUN=`RUN T1C ${W} ${DB}\n`;

function makeMock(opt={}){
  const S={worker:null,dbs:PROT.map((u,i)=>({uuid:u,name:"protected-"+i})),record:null,cron:null,rtStale:0,rtOld:null,rtLag:opt.rtLag??2,frozen:null,calls:[],ignoreCron:false,...opt};
  const mut=(m,u)=>{if(m!=="GET")S.calls.push(m+" "+u.replace(ACCT,"<a>").replace(/\?.*/,""));};
  const ver=(msg,plain="hello",d1)=>{const w=S.worker;const v={id:randomUUID(),number:w.versions.length+1,msg,plain,d1:d1||w.d1};w.versions.push(v);return v;};
  const act=id=>{const w=S.worker;if(w.active!==id){S.rtOld=w.active;S.rtStale=S.rtLag;}w.active=id;};
  const srv=http.createServer((q,s)=>{const ch=[];q.on("data",c=>ch.push(c));q.on("end",()=>{const body=Buffer.concat(ch);const u=q.url,m=q.method;mut(m,u);
    const ok=r=>{s.setHeader("content-type","application/json");s.end(JSON.stringify({success:true,result:r}));};
    const bad=(c,msg,code=400)=>{s.statusCode=code;s.end(JSON.stringify({success:false,errors:[{code:c,message:msg}]}));};
    const w=S.worker,byId=id=>w&&w.versions.find(v=>v.id===id);
    if(u.startsWith("/rt")){if(S.rtRedirect){s.statusCode=302;s.setHeader("location","https://evil.example.com/");return s.end("");}if(S.rtStatus){s.statusCode=S.rtStatus;}if(!w)return s.end("down");if(S.frozen)return s.end(S.frozen);let v=byId(w.active);if(S.rtStale>0){S.rtStale--;v=byId(S.rtOld)||v;}
      return s.end(`${v.msg} | secret present | plain=${v.plain} | d1 bound | record=${S.record??"missing"}`);}
    if(u.includes("/workers/domains"))return S.noDomains?bad(1,"nf",404):ok([]);
    const sc=/\/workers\/scripts\/([^/?]+)/.exec(u),name=sc&&sc[1];
    if(name==="quorum-ai"){if(S.prodHidden)return bad(1,"nf",404);if(u.includes("/deployments"))return ok({deployments:[{id:"p",versions:[{version_id:S.prodVersion||PROD,percentage:100}]}]});return bad(1,"x",404);}
    if(u.includes("/workers/subdomain")&&!sc)return S.noSubdomain?bad(1,"none",404):ok({subdomain:"acct-test"});
    if(/\/d1\/database(\?|$)/.test(u)&&m==="GET")return ok(S.dbs);
    if(/\/d1\/database$/.test(u)&&m==="POST"){if(S.echoToken)return bad(1,"rejected credential "+q.headers.authorization);const b=JSON.parse(body);const uuid=S.forceUuid||randomUUID();if(!S.forceUuid)S.dbs.push({uuid,name:b.name});S.newDb={uuid,name:b.name};return ok({uuid,name:b.name});}
    let dm=/\/d1\/database\/([0-9a-f-]{36})(\/query)?$/.exec(u);
    if(dm){const d=S.dbs.find(x=>x.uuid===dm[1]);if(m==="DELETE"){if(!d)return bad(1,"nf",404);S.dbs=S.dbs.filter(x=>x!==d);return ok({});}
      if(!d)return bad(7404,"not found",404);if(!dm[2])return ok(d);const sql=JSON.parse(body).sql;if(/^CREATE/i.test(sql)){S.record=null;return ok([{results:[]}]);}
      if(/^INSERT/i.test(sql)){S.record="t1c-original";return ok([{results:[]}]);}if(/^SELECT/i.test(sql))return ok([{results:S.record?[{v:S.record}]:[]}]);return ok([{results:[]}]);}
    if(name!==W)return bad(1,"nf",404);
    if(m==="GET"&&/\/scripts\/[^/?]+$/.test(u)&&S.worker)return ok({id:W});
    if(m==="PUT"&&!u.includes("/schedules")){if(S.worker||S.existingWorker)return bad(1,"exists");const t=body.toString("latin1");const meta=/"bindings":(\[.*?\])\}/s.exec(t);const d1=/"id":"([0-9a-f-]{36})"/.exec(t);
      S.worker={versions:[],active:null,d1:d1&&d1[1]};const v=ver("v1");S.worker.active=v.id;S.worker.sub=false;return ok({id:W});}
    if(m==="DELETE"){if(!S.worker)return bad(1,"nf",404);S.worker=null;return ok({});}
    if(!S.worker)return bad(10007,"worker not found",404);
    if(u.includes("/subdomain")){if(m==="POST"){S.worker.sub=true;}return ok({enabled:true,previews_enabled:false,subdomain:"acct-test"});}
    if(u.endsWith("/schedules")){if(m==="PUT"){if(!S.ignoreCron)S.cron=JSON.parse(body)[0].cron;return ok({schedules:[{cron:S.cron}]});}return ok({schedules:S.cron?[{cron:S.cron}]:[]});}
    const lat=w.versions[w.versions.length-1],binds=v=>[{type:"plain_text",name:"PLAIN",text:v.plain},{type:"secret_text",name:"DUMMY"},{type:"d1",name:"DB",id:v.d1}];
    if(u.endsWith("/settings")){if(S.failSettings&&(S.settingsCalls=(S.settingsCalls||0)+1)>(S.failSettingsSkip||0))return bad(1,"boom",500);}
    if(u.endsWith("/settings"))return ok({bindings:binds(lat),compatibility_date:"2026-11-30",compatibility_flags:[],observability:{enabled:true},annotations:{"workers/message":lat.msg,"workers/tag":"t"+lat.number,"workers/triggered_by":"upload"}});
    if(u.endsWith("/secrets"))return ok([{name:"DUMMY",type:"secret_text"}]);
    if(u.includes("/deployments")&&m==="GET")return ok({deployments:[{id:"d",versions:[{version_id:w.active,percentage:100}]}]});
    if(u.includes("/deployments")&&m==="POST"){const id=JSON.parse(body).versions[0].version_id;if(!byId(id))return bad(1,"no such version");act(id);return ok({id:"d2"});}
    if(u.endsWith("/versions")&&m==="GET")return ok({items:w.versions.map(v=>({id:v.id,number:v.number}))});
    if(/\/versions\/[0-9a-f-]{36}$/.test(u)){const v=byId(u.split("/").pop());return ok({id:v.id,number:v.number,resources:{bindings:binds(v).map(({text,...r})=>r),script:{etag:"e"+v.number},script_runtime:{compatibility_date:"2026-11-30",compatibility_flags:[]}}});}
    if(u.includes("/versions")&&m==="POST"){const t=body.toString("latin1");const mm=/"bindings":(\[[^\]]*\])/.exec(t);const okb=mm&&JSON.parse(mm[1]).every(b=>b.type==="inherit");if(!u.includes("bindings_inherit=strict")||!okb)return bad(10057,"not strict");
      const l=/new Response\("(v\d)/.exec(t);const v=ver(l?l[1]:"vX",lat.plain,lat.d1);return ok({id:v.id,number:v.number,resources:{script:{etag:"e"+v.number}}});}
    bad(1,"nf",404);});});
  return {S,srv};
}
async function withMock(opt,fn){if(typeof opt==="function"){fn=opt;opt={};}const m=makeMock(opt);await new Promise(r=>m.srv.listen(0,"127.0.0.1",r));const port=m.srv.address().port;const dir=mkdtempSync(join(tmpdir(),"t1c-"));
  try{await fn({...m,dir,base:`http://127.0.0.1:${port}`});}finally{m.srv.close();rmSync(dir,{recursive:true,force:true});}}
function t1c(ctx,args,{stdin="",env={}}={}){return new Promise(res=>{const p=spawn(process.execPath,[join(TOOLS,"t1c.mjs"),...args],{cwd:ctx.dir,env:{PATH:process.env.PATH,CF_API_TOKEN:TOKEN,QUORUM_TEST_API_BASE:ctx.base,QUORUM_TEST_RUNTIME_URL:ctx.base+"/rt",QUORUM_POLL_MS:"10",QUORUM_RT_TRIES:"6",...env}});let out="";p.stdout.on("data",d=>out+=d);p.stderr.on("data",d=>out+=d);p.stdin.end(stdin);p.on("close",code=>res({code,out}));});}
const alltext=dir=>{let s="";const walk=d=>{for(const f of readdirSync(d,{withFileTypes:true})){const p=join(d,f.name);if(f.isDirectory())walk(p);else s+=readFileSync(p,"latin1");}};walk(dir);return s;};

test("happy path: both cycles, drift present at the second rollback, cron restored by API, archive written, stops before cleanup",async()=>{await withMock(async ctx=>{
  const r=await t1c(ctx,[ACCT,"run"],{stdin:RUN});assert.equal(r.code,0,r.out);assert.match(r.out,/T1C RESULT: 20\/20 acceptance checks passed/);assert.match(r.out,/STOPPED BEFORE CLEANUP/);
  const acc=JSON.parse(readFileSync(join(ctx.dir,"T1C-ACCEPTANCE.json"),"utf8"));for(const id of["C7-cycle2-rollback","C8-cycle2-rollback-with-drift","C9-cron-restored-independently","C10-cycle1-final-compare","C10-cycle2-final-compare","C12-propagation-recorded","C14-sanitised-archive"])assert.ok(acc[id]&&acc[id].ok,id);
  assert.match(acc["C8-cycle2-rollback-with-drift"].detail,/cron is still \*\/10/);
  assert.equal(ctx.S.cron,"0 3 * * *");assert.equal(ctx.S.record,"t1c-original");assert.ok(ctx.S.worker,"nothing deleted before the cleanup step");assert.ok(ctx.S.dbs.some(d=>d.name===DB));
  assert.ok(existsSync(join(ctx.dir,"t1c-evidence.zip")));const ev=readFileSync(join(ctx.dir,"t1c-evidence","events.jsonl"),"utf8");assert.match(ev,/cron_drift_introduced/);assert.match(ev,/cron_restored_via_api/);assert.ok(ev.split("\n").filter(l=>l.includes("runtime_attempt")).length>=7);
  assert.ok(!alltext(ctx.dir).includes(TOKEN),"the token appears in no file or output");assert.ok(!r.out.includes(TOKEN));assert.ok(!ctx.S.calls.some(c=>/DELETE/.test(c)),"no delete during run");
  assert.ok(!ctx.S.calls.some(c=>c.includes("quorum-ai")),"no write ever touches quorum-ai");
  // rollback-with-drift: at least one runtime attempt record shows a stale answer before the match (propagation really recorded)
  assert.match(ev,/"match":false/);});});

test("cleanup: wrong confirmation deletes nothing; right confirmation deletes only the two named resources and verifies the five protected databases and production",async()=>{await withMock(async ctx=>{
  assert.equal((await t1c(ctx,[ACCT,"run"],{stdin:RUN})).code,0);
  const bad=await t1c(ctx,[ACCT,"cleanup"],{stdin:"delete everything\n"});assert.equal(bad.code,1);assert.ok(ctx.S.worker&&ctx.S.dbs.length===6);
  const uuid=ctx.S.dbs.find(d=>d.name===DB).uuid;const good=await t1c(ctx,[ACCT,"cleanup"],{stdin:`DELETE ${W} ${DB} ${uuid.slice(0,8)}\n`});assert.equal(good.code,0,good.out);assert.match(good.out,/CLEANUP VERIFIED/);
  assert.equal(ctx.S.worker,null);assert.deepEqual(ctx.S.dbs.map(d=>d.uuid).sort(),[...PROT].sort());const j=JSON.parse(readFileSync(join(ctx.dir,"t1c-evidence","cleanup-evidence.json"),"utf8"));assert.equal(j.productionWorker.unchanged,true);
  assert.ok(ctx.S.calls.filter(c=>c.startsWith("DELETE")).every(c=>c.includes(W)||c.includes(uuid)));});});

test("cleanup refuses without a finished rehearsal and when a protected database is missing afterwards",async()=>{await withMock(async ctx=>{
  const r=await t1c(ctx,[ACCT,"cleanup"],{stdin:"x\n"});assert.equal(r.code,1);assert.match(r.out,/run.*first/);});
  await withMock(async ctx=>{assert.equal((await t1c(ctx,[ACCT,"run"],{stdin:RUN})).code,0);ctx.S.dbs=ctx.S.dbs.filter(d=>d.uuid!==PROT[0]);const uuid=ctx.S.dbs.find(d=>d.name===DB).uuid;
    const r=await t1c(ctx,[ACCT,"cleanup"],{stdin:`DELETE ${W} ${DB} ${uuid.slice(0,8)}\n`});assert.equal(r.code,1);assert.match(r.out,/protected database\(s\) missing before cleanup/);});});

test("refuses before any change: wrong confirmation, existing Worker, existing database, missing subdomain, malformed account, no token, non-local API base",async()=>{
  await withMock(async ctx=>{const r=await t1c(ctx,[ACCT,"run"],{stdin:"yes\n"});assert.equal(r.code,1);assert.deepEqual(ctx.S.calls,[]);});
  await withMock({existingWorker:true,worker:{versions:[{id:randomUUID(),number:1,msg:"v1",plain:"hello"}],active:null}},async ctx=>{ctx.S.worker.active=ctx.S.worker.versions[0].id;const r=await t1c(ctx,[ACCT,"run"],{stdin:RUN});assert.equal(r.code,1);assert.match(r.out,/already exists/);assert.deepEqual(ctx.S.calls,[]);});
  await withMock(async ctx=>{ctx.S.dbs.push({uuid:randomUUID(),name:DB});const r=await t1c(ctx,[ACCT,"run"],{stdin:RUN});assert.equal(r.code,1);assert.match(r.out,/database named/);assert.deepEqual(ctx.S.calls,[]);});
  await withMock({noSubdomain:true},async ctx=>{const r=await t1c(ctx,[ACCT,"run"],{stdin:RUN});assert.equal(r.code,1);assert.deepEqual(ctx.S.calls,[]);});
  await withMock(async ctx=>{assert.equal((await t1c(ctx,["short","run"],{stdin:RUN})).code,1);assert.equal((await t1c(ctx,[ACCT,"run"],{stdin:RUN,env:{CF_API_TOKEN:""}})).code,1);
    const r=await t1c(ctx,[ACCT,"run"],{stdin:RUN,env:{QUORUM_TEST_API_BASE:"http://evil.example.com"}});assert.equal(r.code,1);assert.match(r.out,/local mock/);assert.deepEqual(ctx.S.calls,[]);});});

test("a created database that carries a protected UUID stops the run before the Worker is created",async()=>{await withMock({forceUuid:PROT[3]},async ctx=>{
  const r=await t1c(ctx,[ACCT,"run"],{stdin:RUN});assert.equal(r.code,1);assert.match(r.out,/protected UUID/);assert.equal(ctx.S.worker,null);assert.equal(ctx.S.record,null);});});

test("stalled propagation: the runtime never returns the original code after the rollback -> the run fails, nothing is deleted, evidence kept",async()=>{await withMock(async ctx=>{
  // freeze the runtime on the v2 text once cycle 1's activation is seen
  const orig=ctx.S;let seen=0;const r0=t1c(ctx,[ACCT,"run"],{stdin:RUN,env:{QUORUM_RT_TRIES:"4"}});
  const iv=setInterval(()=>{const w=orig.worker;if(w&&w.versions.length>=2&&w.versions[w.versions.length-1].msg==="v2"&&w.active===w.versions[w.versions.length-1].id&&!orig.frozen){orig.frozen="v2 | secret present | plain=hello | d1 bound | record=t1c-original";}},2);
  const r=await r0;clearInterval(iv);assert.equal(r.code,1,r.out);assert.match(r.out,/NOT matched|failed/);assert.ok(ctx.S.worker&&ctx.S.dbs.some(d=>d.name===DB),"resources left for review");assert.ok(!ctx.S.calls.some(c=>c.startsWith("DELETE")));
  assert.ok(existsSync(join(ctx.dir,"t1c-evidence","events.jsonl")));});});

test("cron restoration ignored by the API: the independent restoration check fails the run",async()=>{await withMock(async ctx=>{
  const iv=setInterval(()=>{if(ctx.S.worker&&ctx.S.worker.versions.length>=3)ctx.S.ignoreCron=true;},2);const r=await t1c(ctx,[ACCT,"run"],{stdin:RUN});clearInterval(iv);
  assert.equal(r.code,1,r.out);assert.match(r.out,/cron check after the change/);assert.ok(!existsSync(join(ctx.dir,"t1c-evidence.zip")));assert.ok(ctx.S.worker);});});

test("production Worker moved during the rehearsal: C13 fails; a changed production before the run is recorded and stops the final check",async()=>{await withMock(async ctx=>{
  const iv=setInterval(()=>{if(ctx.S.worker&&ctx.S.worker.versions.length>=3)ctx.S.prodVersion="00000000-0000-0000-0000-000000000000";},2);const r=await t1c(ctx,[ACCT,"run"],{stdin:RUN});clearInterval(iv);
  assert.equal(r.code,1,r.out);assert.match(r.out,/C13-production-unchanged/);});});

test("resume: after a failure the same command continues from the failed phase and does not recreate resources",async()=>{await withMock(async ctx=>{
  ctx.S.ignoreCron=true;const a=await t1c(ctx,[ACCT,"run"],{stdin:RUN});assert.equal(a.code,1,a.out);const dbs=ctx.S.dbs.filter(d=>d.name===DB).length;assert.equal(dbs,1);
  ctx.S.ignoreCron=false;const b=await t1c(ctx,[ACCT,"run"],{stdin:RUN});assert.equal(b.code,0,b.out);assert.equal(ctx.S.dbs.filter(d=>d.name===DB).length,1);assert.match(b.out,/phase preflight: already done/);});});

const calls0=ctx=>ctx.S.calls.filter(c=>!/^GET/.test(c));

test("C1: any missing protected database stops the run before any mutation",async()=>{await withMock(async ctx=>{ctx.S.dbs=ctx.S.dbs.filter(d=>d.uuid!==PROT[2]);
  const r=await t1c(ctx,[ACCT,"run"],{stdin:RUN});assert.equal(r.code,1);assert.match(r.out,/protected database\(s\) not found/);assert.deepEqual(ctx.S.calls,[]);assert.equal(ctx.S.worker,null);});});

test("production baseline: unreadable, or on a different version, stops before any mutation (fail closed)",async()=>{
  await withMock({prodHidden:true},async ctx=>{const r=await t1c(ctx,[ACCT,"run"],{stdin:RUN});assert.equal(r.code,1);assert.match(r.out,/not readable/);assert.deepEqual(ctx.S.calls,[]);});
  await withMock({prodVersion:"11111111-1111-1111-1111-111111111111"},async ctx=>{const r=await t1c(ctx,[ACCT,"run"],{stdin:RUN});assert.equal(r.code,1);assert.match(r.out,/not the approved baseline/);assert.deepEqual(ctx.S.calls,[]);});});

test("runtime polling needs HTTP 200 AND the exact response; redirects are rejected",async()=>{
  for(const opt of[{rtStatus:500},{rtRedirect:true}])await withMock(opt,async ctx=>{const r=await t1c(ctx,[ACCT,"run"],{stdin:RUN,env:{QUORUM_RT_TRIES:"3"}});assert.equal(r.code,1,r.out);assert.match(r.out,/NOT matched/);
    const ev=readFileSync(join(ctx.dir,"t1c-evidence","events.jsonl"),"utf8");assert.ok(!/"match":true/.test(ev));if(opt.rtRedirect)assert.match(ev,/rejected/);assert.ok(!calls0(ctx).some(c=>/DELETE/.test(c)));});});

test("test-only overrides are refused (not ignored) in a live run, before any network use",async()=>{
  for(const k of["QUORUM_POLL_MS","QUORUM_RT_TRIES","QUORUM_T1C_DIR","QUORUM_TEST_RUNTIME_URL","DEPLOY_TEST"]){
    const r=await new Promise(res=>{const p=spawn(process.execPath,[join(TOOLS,"t1c.mjs"),ACCT,"run"],{cwd:tmpdir(),env:{PATH:process.env.PATH,CF_API_TOKEN:TOKEN,[k]:"1"}});let out="";p.stdout.on("data",d=>out+=d);p.stderr.on("data",d=>out+=d);p.stdin.end("");p.on("close",code=>res({code,out}));});
    assert.equal(r.code,1);assert.match(r.out,/test-only/);assert.match(r.out,new RegExp(k));assert.ok(!r.out.includes(TOKEN));}
  await withMock(async ctx=>{const r=await t1c(ctx,[ACCT,"run"],{stdin:RUN,env:{QUORUM_TEST_RUNTIME_URL:"https://evil.example.com/"}});assert.equal(r.code,1);assert.match(r.out,/local mock/);assert.deepEqual(ctx.S.calls,[]);});});

test("error paths redact the token (die output, API error text, uncaught errors)",async()=>{await withMock({echoToken:true},async ctx=>{
  const r=await t1c(ctx,[ACCT,"run"],{stdin:RUN});assert.equal(r.code,1);assert.ok(!r.out.includes(TOKEN),"token must not appear");assert.match(r.out,/\[token\]/);assert.ok(!alltext(ctx.dir).includes(TOKEN));});});

test("snapshot take failure: stops, leaves no stale files to compare, never reaches compare",async()=>{await withMock({failSettings:true,failSettingsSkip:1},async ctx=>{
  const {mkdirSync,writeFileSync}=await import("node:fs");mkdirSync(join(ctx.dir,"t1c-before"));writeFileSync(join(ctx.dir,"t1c-before","settings.json"),"{\"stale\":true}");writeFileSync(join(ctx.dir,"t1c-before","active_version.json"),"{}");
  const r=await t1c(ctx,[ACCT,"run"],{stdin:RUN});assert.equal(r.code,1,r.out);assert.match(r.out,/snapshot t1c-before failed|baseline|settings/i);assert.ok(!existsSync(join(ctx.dir,"t1c-before","settings.json")),"stale snapshot must be removed");assert.ok(!/compare/.test(readdirSync(join(ctx.dir,"t1c-evidence","logs")).join()));});});

test("interruption safety: a rollback that already took effect is only re-verified; propagation evidence persists; no second upload",async()=>{await withMock(async ctx=>{
  const iv=setInterval(()=>{const w=ctx.S.worker;if(w&&w.versions.length>=2&&w.versions[1].msg==="v2"&&w.active===w.versions[1].id&&!ctx.S.frozen)ctx.S.frozen="v2 | secret present | plain=hello | d1 bound | record=t1c-original";},2);
  const a=await t1c(ctx,[ACCT,"run"],{stdin:RUN,env:{QUORUM_RT_TRIES:"3"}});clearInterval(iv);assert.equal(a.code,1,a.out);
  const n1=readFileSync(join(ctx.dir,"t1c-evidence","events.jsonl"),"utf8").split("\n").filter(l=>l.includes("runtime_attempt")).length;const vcount=ctx.S.worker.versions.length;
  ctx.S.frozen=null;const b=await t1c(ctx,[ACCT,"run"],{stdin:RUN});assert.equal(b.code,0,b.out);assert.match(readFileSync(join(ctx.dir,"t1c-evidence","events.jsonl"),"utf8"),/already applied: verifying only/);
  assert.equal(ctx.S.worker.versions.length,vcount+1,"only cycle 2 adds a version (cycle 1 is not redone)");
  const n2=readFileSync(join(ctx.dir,"t1c-evidence","events.jsonl"),"utf8").split("\n").filter(l=>l.includes("runtime_attempt")).length;assert.ok(n2>n1,"earlier attempts kept");
  const st=JSON.parse(readFileSync(join(ctx.dir,"t1c-state.json"),"utf8"));assert.equal(st.propagation.cycle1.runtime_attempts>=3,true);});});

test("interruption safety: a live state that matches neither the pre- nor post-state stops with no mutation",async()=>{await withMock(async ctx=>{
  const iv=setInterval(()=>{const w=ctx.S.worker;if(w&&w.versions.length>=2&&w.versions[1].msg==="v2"&&w.active===w.versions[1].id&&!ctx.S.frozen)ctx.S.frozen="v2 | secret present | plain=hello | d1 bound | record=t1c-original";},2);
  const a=await t1c(ctx,[ACCT,"run"],{stdin:RUN,env:{QUORUM_RT_TRIES:"3"}});clearInterval(iv);assert.equal(a.code,1);ctx.S.frozen=null;
  // tamper between runs: an unknown version becomes active
  const w=ctx.S.worker;const extra={id:randomUUID(),number:9,msg:"vZ",plain:"hello",d1:w.d1};w.versions.push(extra);w.active=extra.id;
  const before=ctx.S.calls.length;const b=await t1c(ctx,[ACCT,"run"],{stdin:RUN});assert.equal(b.code,1);assert.match(b.out,/ambiguous|not the expected/);
  assert.deepEqual(ctx.S.calls.slice(before).filter(c=>!/^GET/.test(c)),[]);});
  await withMock(async ctx=>{ // interrupted creation: database exists, no record in this folder
    ctx.S.ignoreCron=false;const a=await t1c(ctx,[ACCT,"run"],{stdin:RUN,env:{QUORUM_T1C_DIR:"x"}});assert.equal(a.code,0,a.out);rmSync(join(ctx.dir,"t1c-state.json"));
    const r=await t1c(ctx,[ACCT,"run"],{stdin:RUN});assert.equal(r.code,1);assert.ok(/already exists|no record of creating/.test(r.out));});});

test("archive contains the acceptance results and final state; the zip hash is recorded outside it and matches",async()=>{await withMock(async ctx=>{
  const r=await t1c(ctx,[ACCT,"run"],{stdin:RUN});assert.equal(r.code,0,r.out);const {spawnSync}=await import("node:child_process");const {createHash}=await import("node:crypto");
  const lst=spawnSync("python3",["-c","import zipfile,sys;print('\\n'.join(zipfile.ZipFile(sys.argv[1]).namelist()))",join(ctx.dir,"t1c-evidence.zip")]).stdout.toString();
  for(const f of["T1C-ACCEPTANCE.json","final-state.json","MANIFEST.sha256","t1c-state.json"])assert.ok(lst.includes(f),f);assert.ok(!/\.salt/.test(lst));assert.ok(!/C14/.test(spawnSync("python3",["-c","import zipfile,sys;print(zipfile.ZipFile(sys.argv[1]).read('T1C-ACCEPTANCE.json').decode())",join(ctx.dir,"t1c-evidence.zip")]).stdout.toString()),"C14 cannot be inside the archive it describes");
  const h=createHash("sha256").update(readFileSync(join(ctx.dir,"t1c-evidence.zip"))).digest("hex");assert.equal(readFileSync(join(ctx.dir,"t1c-evidence.zip.sha256"),"utf8").split(" ")[0],h);assert.equal(JSON.parse(readFileSync(join(ctx.dir,"T1C-ACCEPTANCE-FINAL.json"),"utf8")).archiveSha256,h);assert.ok(r.out.includes(h));});});

test("cleanup revalidation: wrong account, changed production, wrong D1 binding, changed active version or missing protected database all refuse before any delete; no force flag",async()=>{
  const OTHER="c".repeat(32);
  const prep=async fn=>withMock(async ctx=>{assert.equal((await t1c(ctx,[ACCT,"run"],{stdin:RUN})).code,0);const uuid=ctx.S.dbs.find(d=>d.name===DB).uuid;await fn(ctx,`DELETE ${W} ${DB} ${uuid.slice(0,8)}\n`);});
  const refused=async(ctx,conf,args=[ACCT,"cleanup"])=>{const n=ctx.S.calls.length;const r=await t1c(ctx,args,{stdin:conf});assert.equal(r.code,1,r.out);assert.equal(ctx.S.calls.slice(n).filter(c=>/^DELETE/.test(c)).length,0);return r;};
  await prep(async(ctx,c)=>{await refused(ctx,c,[OTHER,"cleanup"]);});
  await prep(async(ctx,c)=>{ctx.S.prodVersion="22222222-2222-2222-2222-222222222222";await refused(ctx,c);});
  await prep(async(ctx,c)=>{ctx.S.prodHidden=true;await refused(ctx,c);});
  await prep(async(ctx,c)=>{ctx.S.worker.versions.forEach(v=>{v.d1="other-db-id";});await refused(ctx,c);});
  await prep(async(ctx,c)=>{const w=ctx.S.worker;const x={id:randomUUID(),number:7,msg:"vZ",plain:"hello",d1:w.d1};w.versions.push(x);w.active=x.id;await refused(ctx,c);});
  await prep(async(ctx,c)=>{ctx.S.dbs=ctx.S.dbs.filter(d=>d.uuid!==PROT[1]);await refused(ctx,c);});
  await prep(async(ctx,c)=>{const r=await t1c(ctx,[ACCT,"cleanup"],{stdin:c});assert.equal(r.code,0,r.out);assert.ok(!ctx.S.calls.some(x=>/force/.test(x))&&!ctx.S.calls.some(x=>/DELETE.*\?/.test(x)));assert.match(r.out,/No force flag/);});});
