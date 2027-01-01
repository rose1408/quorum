// Tests for docs/owner-tools/cutover.mjs (the guided cutover launcher) against a LOCAL mock of the Cloudflare API only: no network, no real token.
// The launcher is exercised in its test mode (DEPLOY_TEST=1, local mock, throwaway Worker name); production pins are tested separately.
import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import {spawn,spawnSync} from "node:child_process";
import {mkdtempSync,readFileSync,writeFileSync,readdirSync,rmSync,mkdirSync,existsSync} from "node:fs";
import {tmpdir} from "node:os";
import {join,dirname} from "node:path";
import {fileURLToPath} from "node:url";
import {randomUUID} from "node:crypto";

const TOOLS=join(dirname(fileURLToPath(import.meta.url)),"..","docs","owner-tools");
const ACCT="a".repeat(32),NAME="quorum-deploy-test",TOKEN="tok-TOPSECRET-cut"+"x".repeat(23);

// ---- mock Cloudflare ------------------------------------------------------------------------------------------------
function makeMock(){
  const S={versions:[],active:null,lag:0,pending:null,pendingAfter:0,ignoreDeploy:false,rtLag:0,rtCalls:0,cron:"0 3 * * *",observability:{enabled:true},plain:"hello",domainsOk:true,api:[]};
  const mk=(compat="2026-11-30",msg="v")=>{const v={id:randomUUID(),number:S.versions.length+1,compat,etag:"e"+(S.versions.length+1),msg,plain:S.plain};S.versions.push(v);return v;};
  const first=mk();S.active=first.id;S.served=first.id;
  const latest=()=>S.versions[S.versions.length-1];
  const byId=id=>S.versions.find(v=>v.id===id);
  const binds=v=>[{type:"plain_text",name:"PLAIN",text:v.plain},{type:"secret_text",name:"DUMMY"},{type:"d1",name:"DB",id:v.d1||"d1-id"}];
  S.activate=id=>{if(S.lag>0){S.pending=id;S.pendingAfter=S.lag;}else{S.active=id;S.served=id;}};
  const srv=http.createServer((q,s)=>{const ch=[];q.on("data",c=>ch.push(c));q.on("end",()=>{const body=Buffer.concat(ch);const u=q.url;
    const ok=r=>{s.setHeader("content-type","application/json");s.end(JSON.stringify({success:true,result:r}));};
    const tick=()=>{if(S.pending&&--S.pendingAfter<=0){S.active=S.pending;S.served=S.pending;S.pending=null;}};
    if(u.startsWith("/rt")){S.rtCalls++;const v=byId(S.served);if(S.rtLag>0&&S.rtCalls<=S.rtLag){return s.end("response of "+byId(S.rtOld||S.served).msg);}return s.end("response of "+v.msg);}
    if(u==="/__state")return ok({active:S.active,served:S.served,versions:S.versions.map(v=>v.id)});
    if(u.startsWith("/__dash_edit")){const v=mk(latest().compat,"edited");v.plain=latest().plain;S.activate(v.id);return ok({id:v.id});}   // a dashboard edit: new version made from the LATEST uploaded one, and deployed
    if(u.startsWith("/__stage")){const v=mk("2026-11-30","stranger");if(u.includes("d1=other"))v.d1="other-db";return ok({id:v.id});}
    if(u.startsWith("/__cron")){S.cron="*/10 * * * *";return ok(1);}
    if(u.startsWith("/__var")){S.plain="changed";latest().plain="changed";return ok(1);}
    if(u.startsWith("/__obs")){S.observability={enabled:false};return ok(1);}
    if(u.endsWith("/settings"))return ok({bindings:binds(latest()),compatibility_date:latest().compat,compatibility_flags:[],observability:S.observability,annotations:{"workers/message":latest().msg,"workers/tag":"t"+latest().number,"workers/triggered_by":"upload",...(latest().extraAnno||{})}});
    if(u.endsWith("/schedules"))return ok({schedules:[{cron:S.cron}]});
    if(u.endsWith("/secrets"))return ok([{name:"DUMMY",type:"secret_text"}]);
    if(u.endsWith("/subdomain"))return ok({enabled:true,previews_enabled:false});
    if(u.includes("/workers/domains")){if(S.domainsOk)return ok([]);s.statusCode=404;return s.end("{}");}
    if(u.includes("/deployments")&&q.method==="GET"){tick();return ok({deployments:[{id:"d",versions:[{version_id:S.active,percentage:100}]}]});}
    if(u.includes("/deployments")&&q.method==="POST"){const b=JSON.parse(body);const id=b.versions[0].version_id;if(!byId(id)){s.statusCode=400;return s.end(JSON.stringify({success:false,errors:[{code:1,message:"no such version"}]}));}if(!S.ignoreDeploy)S.activate(id);return ok({id:"d2"});}
    if(u.endsWith("/versions")&&q.method==="GET")return ok({items:S.versions.map(v=>({id:v.id,number:v.number}))});
    if(/\/versions\/[0-9a-f-]{36}$/.test(u)){const v=byId(u.split("/").pop());return ok({id:v.id,number:v.number,resources:{bindings:binds(v).map(({text,...r})=>r),script:{etag:v.etag},script_runtime:{compatibility_date:v.compat,compatibility_flags:[]}}});}
    if(u.includes("/versions")&&q.method==="POST"){const t=body.toString("latin1");const m=/"bindings":(\[[^\]]*\])/.exec(t);const all=m&&JSON.parse(m[1]).every(b=>b.type==="inherit");
      if(!u.includes("bindings_inherit=strict")||!all){s.statusCode=400;return s.end(JSON.stringify({success:false,errors:[{code:10057,message:"not strict/inherit"}]}));}
      const v=mk(latest().compat,"v"+(S.versions.length+1));v.plain=latest().plain;return ok({id:v.id,number:v.number,resources:{script:{etag:v.etag}}});}
    s.statusCode=404;s.end("{}");});});
  return {S,srv,latest};
}

async function withMock(fn){const m=makeMock();await new Promise(r=>m.srv.listen(0,"127.0.0.1",r));const port=m.srv.address().port;const dir=mkdtempSync(join(tmpdir(),"qcut-"));
  try{await fn({...m,port,dir,base:`http://127.0.0.1:${port}`});}finally{m.srv.close();rmSync(dir,{recursive:true,force:true});}}
const snapTake=(ctx,folder)=>new Promise(res=>{const p=spawn(process.execPath,[join(TOOLS,"snapshot.mjs"),"take",ACCT,NAME,folder],{cwd:ctx.dir,env:{PATH:process.env.PATH,CF_API_TOKEN:TOKEN,QUORUM_TEST_API_BASE:ctx.base}});let o="";p.stdout.on("data",d=>o+=d);p.stderr.on("data",d=>o+=d);p.on("close",c=>res({status:c,stdout:o,stderr:""}));});
async function prepare(ctx,{pfExit=0,ageMs=0}={}){
  writeFileSync(join(ctx.dir,"worker.single.mjs"),"export default{fetch(){return new Response('x')}}");writeFileSync(join(ctx.dir,"MANIFEST.json"),"{}");
  const r=await snapTake(ctx,join(ctx.dir,"preflight-out","before"));assert.equal(r.status,0,r.stdout+r.stderr);
  writeFileSync(join(ctx.dir,"preflight-out","preflight-evidence.json"),JSON.stringify({exitCode:pfExit,result:pfExit===0?"ALL CHECKS PASSED":"STOPPED: x",finishedUtc:new Date(Date.now()-ageMs).toISOString(),facts:{}}));}
// runs the launcher; answers every "Type exactly X to continue" prompt with X unless `answers[X]` says otherwise; `on[regex]` is called once when that text appears in the output
function launch(ctx,{answers={},on={},env={},token=TOKEN}={}){return new Promise(res=>{
  const p=spawn(process.execPath,[join(TOOLS,"cutover.mjs"),ACCT],{cwd:ctx.dir,env:{PATH:process.env.PATH,CF_API_TOKEN:token,QUORUM_TEST_API_BASE:ctx.base,DEPLOY_TEST:"1",QUORUM_POLL_MS:"10",...env}});
  let out="",seen=0;const fired=new Set(),typed=[];
  const onData=d=>{out+=d;const re=/Type exactly\s+(.+?)\s+to continue/g;re.lastIndex=seen;let m;while((m=re.exec(out))){seen=re.lastIndex;const w=m[1];typed.push(w);const a=answers[w];if(a===null){p.stdin.end();}else p.stdin.write((a===undefined?w:a)+"\n");}
    for(const [k,f] of Object.entries(on)){if(!fired.has(k)&&new RegExp(k).test(out)){fired.add(k);f();}}};
  p.stdout.on("data",onData);p.stderr.on("data",onData);const kill=setTimeout(()=>{out+="\n[test harness: launcher did not finish in 40 s, stopped]";p.kill();},40000);p.on("close",code=>{clearTimeout(kill);res({code,out,typed});});});}
const state=async ctx=>(await (await fetch(ctx.base+"/__state")).json()).result;
const evid=ctx=>JSON.parse(readFileSync(join(ctx.dir,"cutover-out","cutover-evidence.json"),"utf8"));

test("happy path: pinned inputs, before2 IDENTICAL, approval, upload then separate activation, after IDENTICAL, evidence without the token",async()=>{await withMock(async ctx=>{
  await prepare(ctx);const s0=await state(ctx);const r=await launch(ctx);
  assert.equal(r.code,0,r.out);assert.match(r.out,/CUTOVER STEPS COMPLETED/);
  const s1=await state(ctx);assert.equal(s1.versions.length,s0.versions.length+1);assert.notEqual(s1.active,s0.active);assert.equal(s1.active,s1.versions[s1.versions.length-1]);
  assert.ok(r.typed[0].startsWith("APPROVED "+NAME+" "),r.typed.join("|"));assert.ok(r.typed.some(t=>t==="UPLOAD "+NAME));assert.ok(r.typed.some(t=>t.startsWith("DEPLOY "+NAME+" ")));
  assert.ok(r.typed.indexOf("UPLOAD "+NAME)<r.typed.findIndex(t=>t.startsWith("DEPLOY ")),"upload must precede activation");
  const e=evid(ctx);assert.ok(e.stages.every(x=>x.ok));assert.ok(JSON.stringify(e).indexOf(TOKEN)<0);assert.ok(r.out.indexOf(TOKEN)<0);
  assert.ok(existsSync(join(ctx.dir,"cutover-out","after",".salt"))&&existsSync(join(ctx.dir,"cutover-out","before2",".salt")));});});
test("a wrong approval phrase changes nothing",async()=>{await withMock(async ctx=>{await prepare(ctx);const s0=await state(ctx);
  const r=await launch(ctx,{answers:new Proxy({},{get:(t,k)=>String(k).startsWith("APPROVED ")?"yes":undefined})});
  assert.equal(r.code,1,r.out);assert.match(r.out,/approval phrase not typed/);const s1=await state(ctx);
  assert.equal(s1.versions.length,s0.versions.length);assert.equal(s1.active,s0.active);assert.ok(!r.typed.some(t=>t.startsWith("UPLOAD ")));});});
test("production pins: a bundle that is not the verified final-1 bundle is refused before anything else",()=>{
  const dir=mkdtempSync(join(tmpdir(),"qcut-"));writeFileSync(join(dir,"worker.single.mjs"),"not the release");writeFileSync(join(dir,"MANIFEST.json"),"{}");
  const r=spawnSync(process.execPath,[join(TOOLS,"cutover.mjs"),ACCT],{cwd:dir,env:{PATH:process.env.PATH,CF_API_TOKEN:TOKEN},encoding:"utf8"});
  assert.equal(r.status,1);assert.match(r.stdout,/SHA-256 mismatch/);assert.match(r.stdout,/bundle is [0-9a-f]{64}/);assert.ok(!(r.stdout+r.stderr).includes(TOKEN));rmSync(dir,{recursive:true,force:true});});
test("DEPLOY_TEST without a local mock, and a non-local mock base, are refused",()=>{
  let r=spawnSync(process.execPath,[join(TOOLS,"cutover.mjs"),ACCT],{env:{PATH:process.env.PATH,DEPLOY_TEST:"1"},encoding:"utf8"});assert.equal(r.status,2);
  r=spawnSync(process.execPath,[join(TOOLS,"cutover.mjs"),ACCT],{env:{PATH:process.env.PATH,QUORUM_TEST_API_BASE:"https://evil.example"},encoding:"utf8"});assert.equal(r.status,2);});
test("bad token shape is refused before any request",async()=>{await withMock(async ctx=>{await prepare(ctx);const n0=0;const r=await launch(ctx,{token:"bad token with spaces"});assert.equal(r.code,2,r.out);assert.match(r.out,/token input rejected/);
  assert.equal((await state(ctx)).versions.length,1);});});
test("missing, failed or stale preflight evidence stops before any change",async()=>{
  for(const opt of [{pfExit:1},{ageMs:13*3600e3}]){await withMock(async ctx=>{await prepare(ctx,opt);const r=await launch(ctx);assert.equal(r.code,1,r.out);assert.match(r.out,/old or failed preflight/);assert.equal((await state(ctx)).versions.length,1);});}
  await withMock(async ctx=>{writeFileSync(join(ctx.dir,"worker.single.mjs"),"export default{}");writeFileSync(join(ctx.dir,"MANIFEST.json"),"{}");const r=await launch(ctx);assert.equal(r.code,1);assert.equal((await state(ctx)).versions.length,1);});});
test("drift between the preflight snapshot and before2 stops before the approval prompt",async()=>{await withMock(async ctx=>{await prepare(ctx);await fetch(ctx.base+"/__cron");
  const r=await launch(ctx);assert.equal(r.code,1,r.out);assert.match(r.out,/differ/);assert.ok(!r.typed.some(t=>t.startsWith("APPROVED")));assert.equal((await state(ctx)).versions.length,1);});});
test("declining activation after the upload leaves production untouched, and a rerun resumes without a second upload",async()=>{await withMock(async ctx=>{await prepare(ctx);const s0=await state(ctx);
  const r1=await launch(ctx,{answers:new Proxy({},{get:(t,k)=>String(k).startsWith("DEPLOY ")?"no":undefined})});
  assert.equal(r1.code,1,r1.out);const s1=await state(ctx);assert.equal(s1.versions.length,s0.versions.length+1);assert.equal(s1.active,s0.active);
  const r2=await launch(ctx);assert.equal(r2.code,0,r2.out);assert.match(r2.out,/Resuming/);const s2=await state(ctx);assert.equal(s2.versions.length,s1.versions.length,"a second upload was made");assert.equal(s2.active,s2.versions[s2.versions.length-1]);
  assert.ok(!r2.typed.some(t=>t.startsWith("UPLOAD ")));const e2=evid(ctx);assert.ok(e2.previousRun&&e2.previousRun.result.startsWith("STOPPED"),"earlier run evidence was not kept");});});
test("configuration drift after activation: rollback is offered, typed twice, and restores the baseline version",async()=>{await withMock(async ctx=>{await prepare(ctx);const s0=await state(ctx);
  const r=await launch(ctx,{on:{"DEPLOYED and VERIFIED":()=>{fetch(ctx.base+"/__obs");}}});
  assert.equal(r.code,1,r.out);assert.ok(r.typed.includes("ROLLBACK-NOW"));assert.ok(r.typed.some(t=>t.startsWith("ROLLBACK "+NAME)));const s=await state(ctx);assert.equal(s.active,s0.active);
  assert.ok(evid(ctx).stages.some(x=>x.name==="rollback to baseline"&&x.ok));});});
test("drift after activation and the rollback declined: production stays on the new version and the run fails loudly",async()=>{await withMock(async ctx=>{await prepare(ctx);const s0=await state(ctx);
  const r=await launch(ctx,{on:{"DEPLOYED and VERIFIED":()=>{fetch(ctx.base+"/__obs");}},answers:{"ROLLBACK-NOW":"no"}});
  assert.equal(r.code,1,r.out);assert.match(r.out,/STOPPED/);const s=await state(ctx);assert.notEqual(s.active,s0.active);});});

// ---- interrupted-run recovery: it can never activate an unexpected version, skip the approval, or upload twice ----
const tool=(ctx,script,args,stdin="")=>new Promise(res=>{const p=spawn(process.execPath,[join(TOOLS,script),...args],{cwd:ctx.dir,env:{PATH:process.env.PATH,CF_API_TOKEN:TOKEN,QUORUM_TEST_API_BASE:ctx.base,DEPLOY_TEST:"1",QUORUM_POLL_MS:"10"}});let o="";p.stdout.on("data",d=>o+=d);p.stderr.on("data",d=>o+=d);p.on("close",c=>res({code:c,out:o}));p.stdin.end(stdin);});
const manualUpload=async ctx=>{const b=join(ctx.dir,"preflight-out","before");const r1=await tool(ctx,"snapshot.mjs",["take",ACCT,NAME,join(ctx.dir,"cutover-out","before2"),b]);assert.equal(r1.code,0,r1.out);
  const r2=await tool(ctx,"deploy-inherit.mjs",[ACCT,NAME,join(ctx.dir,"worker.single.mjs"),join(ctx.dir,"cutover-out","before2","settings.json"),"--apply"],"UPLOAD "+NAME+"\n");assert.equal(r2.code,0,r2.out);};
test("resume with upload evidence that this launcher did not create: the approval phrase is required again, and a wrong one activates nothing",async()=>{await withMock(async ctx=>{await prepare(ctx);const s0=await state(ctx);await manualUpload(ctx);const s1=await state(ctx);assert.equal(s1.versions.length,s0.versions.length+1);
  const r=await launch(ctx,{answers:new Proxy({},{get:(t,k)=>String(k).startsWith("APPROVED ")?"no":undefined})});
  assert.equal(r.code,1,r.out);assert.match(r.out,/approval phrase is required again/);assert.ok(r.typed.some(t=>t.startsWith("APPROVED ")));assert.ok(!r.typed.some(t=>t.startsWith("DEPLOY ")));
  const s2=await state(ctx);assert.equal(s2.active,s0.active);assert.equal(s2.versions.length,s1.versions.length);
  const r2=await launch(ctx);assert.equal(r2.code,0,r2.out);assert.ok(r2.typed[0].startsWith("APPROVED "));const s3=await state(ctx);assert.equal(s3.versions.length,s1.versions.length,"a second upload was made");assert.equal(s3.active,s3.versions[s3.versions.length-1]);});});
test("after a rollback the upload evidence is retired: a rerun refuses and offers no activation",async()=>{await withMock(async ctx=>{await prepare(ctx);const s0=await state(ctx);
  const r=await launch(ctx,{on:{"DEPLOYED and VERIFIED":()=>{fetch(ctx.base+"/__obs");}}});assert.equal(r.code,1);assert.equal((await state(ctx)).active,s0.active);
  const r2=await launch(ctx);assert.equal(r2.code,1,r2.out);assert.match(r2.out,/rollback was started in an earlier run/);assert.ok(!r2.typed.some(t=>t.startsWith("DEPLOY ")||t.startsWith("APPROVED ")));assert.equal((await state(ctx)).active,s0.active);});});
test("a crash inside the upload (intent left, version staged, no evidence): a rerun refuses to upload again",async()=>{await withMock(async ctx=>{await prepare(ctx);const s0=await state(ctx);
  // simulate: the upload reached Cloudflare but the evidence was lost
  const r1=await tool(ctx,"deploy-inherit.mjs",[ACCT,NAME,join(ctx.dir,"worker.single.mjs"),join(ctx.dir,"preflight-out","before","settings.json"),"--apply"],"UPLOAD "+NAME+"\n");assert.equal(r1.code,0,r1.out);
  rmSync(join(ctx.dir,"upload-evidence-"+NAME+".json"));mkdirSync(join(ctx.dir,"cutover-out"),{recursive:true});writeFileSync(join(ctx.dir,"cutover-out","upload-intent.json"),"{}");
  const s1=await state(ctx);assert.equal(s1.versions.length,s0.versions.length+1);
  const r=await launch(ctx);assert.equal(r.code,1,r.out);assert.match(r.out,/Do NOT upload again/);assert.ok(!r.typed.some(t=>t.startsWith("UPLOAD ")||t.startsWith("APPROVED ")));
  const s2=await state(ctx);assert.equal(s2.versions.length,s1.versions.length);assert.equal(s2.active,s0.active);});});
test("an intent file from a declined upload (nothing staged) does not block a fresh run",async()=>{await withMock(async ctx=>{await prepare(ctx);mkdirSync(join(ctx.dir,"cutover-out"),{recursive:true});writeFileSync(join(ctx.dir,"cutover-out","upload-intent.json"),"{}");
  const r=await launch(ctx);assert.equal(r.code,0,r.out);assert.ok(!existsSync(join(ctx.dir,"cutover-out","upload-intent.json")));});});
test("the evidence is written after every stage, so a crash mid-run leaves the record recovery depends on",async()=>{await withMock(async ctx=>{await prepare(ctx);
  const r=await launch(ctx,{answers:new Proxy({},{get:(t,k)=>String(k).startsWith("DEPLOY ")?"no":undefined})});assert.equal(r.code,1);
  const e=evid(ctx);assert.ok(e.stages.some(x=>x.name==="owner approval phrase typed"&&x.ok)&&e.stages.some(x=>x.name==="version uploaded, NOT live"&&x.ok));});});
