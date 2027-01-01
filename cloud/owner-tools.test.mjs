// Regression tests for the owner tools (docs/owner-tools). They run against a LOCAL mock of the Cloudflare API only: no network, no real token.
// Each test pins one behaviour found during the T1 rehearsal or reviewed by ChatGPT.
import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import {spawn} from "node:child_process";
import {mkdtempSync,readFileSync,writeFileSync,readdirSync,rmSync,mkdirSync} from "node:fs";
import {tmpdir} from "node:os";
import {join,dirname} from "node:path";
import {fileURLToPath} from "node:url";
import {randomUUID} from "node:crypto";

const TOOLS=join(dirname(fileURLToPath(import.meta.url)),"..","docs","owner-tools");
const ACCT="a".repeat(32),NAME="quorum-deploy-test",TOKEN="tok-TOPSECRET-123";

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
async function withMock(fn){const m=makeMock();await new Promise(r=>m.srv.listen(0,"127.0.0.1",r));const port=m.srv.address().port;const dir=mkdtempSync(join(tmpdir(),"qot-"));
  try{await fn({...m,port,dir,base:`http://127.0.0.1:${port}`});}finally{m.srv.close();rmSync(dir,{recursive:true,force:true});}}

function run(script,args,{cwd,stdin="",env={}}){return new Promise(res=>{const p=spawn(process.execPath,[join(TOOLS,script),...args],{cwd,env:{PATH:process.env.PATH,CF_API_TOKEN:TOKEN,...env}});let out="";p.stdout.on("data",d=>out+=d);p.stderr.on("data",d=>out+=d);p.stdin.end(stdin);p.on("close",code=>res({code,out}));});}
const tools=(ctx,extra={})=>({cwd:ctx.dir,env:{QUORUM_TEST_API_BASE:ctx.base,DEPLOY_TEST:"1",QUORUM_POLL_MS:"10",...extra}});
const take=(ctx,folder,salt)=>run("snapshot.mjs",["take",ACCT,NAME,folder,...(salt?[salt]:[])],tools(ctx));
const cmp=(ctx,a,b,...f)=>run("snapshot.mjs",["compare",a,b,...f],tools(ctx));
const dep=(ctx,args,stdin="",env={})=>run("deploy-inherit.mjs",[ACCT,NAME,join(ctx.dir,"b.mjs"),join(ctx.dir,"before","settings.json"),...args],{...tools(ctx,env),stdin});
async function setup(ctx){writeFileSync(join(ctx.dir,"b.mjs"),"export default{fetch(){return new Response('x')}}");const r=await take(ctx,join(ctx.dir,"before"));assert.equal(r.code,0,r.out);}
const evidence=ctx=>JSON.parse(readFileSync(join(ctx.dir,`upload-evidence-${NAME}.json`),"utf8"));
const upload=async ctx=>{const r=await dep(ctx,["--apply"],`UPLOAD ${NAME}\n`);assert.equal(r.code,0,r.out);return evidence(ctx).versionId;};
const activate=async(ctx,vid,extra=[])=>dep(ctx,["--deploy",vid,...extra],`DEPLOY ${NAME} ${vid.slice(0,8)}\n`);
const rollback=async(ctx,vid,extra=[])=>dep(ctx,["--rollback",vid,...extra],`ROLLBACK ${NAME} ${vid.slice(0,8)}\n`);

// ---- snapshot normalisation -----------------------------------------------------------------------------------------
test("only the three known version annotations are ignored; versions that differ only by them compare IDENTICAL",async()=>{await withMock(async ctx=>{
  await setup(ctx);const v2=await upload(ctx);assert.ok(v2);   // the latest uploaded version now has other annotation values (message, tag)
  const r=await take(ctx,join(ctx.dir,"after"),join(ctx.dir,"before"));assert.equal(r.code,0,r.out);
  const c=await cmp(ctx,join(ctx.dir,"before"),join(ctx.dir,"after"));assert.equal(c.code,0,c.out);assert.match(c.out,/IDENTICAL/);});});

test("an unknown annotation key, or any other metadata change, is still a difference",async()=>{await withMock(async ctx=>{
  await setup(ctx);ctx.latest().extraAnno={"workers/unexpected":"x"};
  const r=await take(ctx,join(ctx.dir,"after"),join(ctx.dir,"before"));assert.equal(r.code,0,r.out);
  const c=await cmp(ctx,join(ctx.dir,"before"),join(ctx.dir,"after"));assert.equal(c.code,1,c.out);assert.match(c.out,/DIFFERS\s+settings\.json/);});});

test("observability drift is reported as a difference and listed per field",async()=>{await withMock(async ctx=>{
  await setup(ctx);await fetch(ctx.base+"/__obs");
  await take(ctx,join(ctx.dir,"after"),join(ctx.dir,"before"));const c=await cmp(ctx,join(ctx.dir,"before"),join(ctx.dir,"after"));
  assert.equal(c.code,1,c.out);assert.match(c.out,/field observability\s+DIFFERS/);});});

test("fields the API does not report are listed as NOT REPORTED, never silently treated as verified",async()=>{await withMock(async ctx=>{
  await setup(ctx);await take(ctx,join(ctx.dir,"after"),join(ctx.dir,"before"));const c=await cmp(ctx,join(ctx.dir,"before"),join(ctx.dir,"after"));
  assert.match(c.out,/field logpush\s+NOT REPORTED/);assert.match(c.out,/field tail_consumers\s+NOT REPORTED/);});});

// ---- active version vs latest uploaded version ------------------------------------------------------------------------
test("after a rollback the ACTIVE version decides: settings.json (latest uploaded) may differ, active_version.json must match",async()=>{await withMock(async ctx=>{
  await setup(ctx);const v1=ctx.S.versions[0].id;const v2=await upload(ctx);ctx.latest().compat="2026-12-01";   // the latest uploaded version carries another compat date
  assert.equal((await activate(ctx,v2)).code,0);assert.equal((await rollback(ctx,v1)).code,0);
  await take(ctx,join(ctx.dir,"rb"),join(ctx.dir,"before"));
  const c=await cmp(ctx,join(ctx.dir,"before"),join(ctx.dir,"rb"),"--expect-active",v1);assert.equal(c.code,0,c.out);
  assert.match(c.out,/ACTIVE VERSION is the expected/);assert.match(c.out,/judged from the active version/);});});

test("a real drift of the active version content is a difference",async()=>{await withMock(async ctx=>{
  await setup(ctx);ctx.S.versions[0].d1="other-database-id";
  await take(ctx,join(ctx.dir,"after"),join(ctx.dir,"before"));const c=await cmp(ctx,join(ctx.dir,"before"),join(ctx.dir,"after"));
  assert.equal(c.code,1,c.out);assert.match(c.out,/DIFFERS\s+active_version\.json/);});});

test("a snapshot without active-version evidence (older format) is UNVERIFIED, not IDENTICAL",async()=>{await withMock(async ctx=>{
  await setup(ctx);await take(ctx,join(ctx.dir,"after"),join(ctx.dir,"before"));rmSync(join(ctx.dir,"before","active_version.json"));
  const c=await cmp(ctx,join(ctx.dir,"before"),join(ctx.dir,"after"));assert.equal(c.code,2,c.out);assert.match(c.out,/UNVERIFIED\s+active_version\.json/);});});

test("endpoint unavailable in both snapshots is UNVERIFIED; available in only one is a difference",async()=>{await withMock(async ctx=>{
  await setup(ctx);ctx.S.domainsOk=false;await take(ctx,join(ctx.dir,"u1"),join(ctx.dir,"before"));await take(ctx,join(ctx.dir,"u2"),join(ctx.dir,"before"));
  assert.equal((await cmp(ctx,join(ctx.dir,"u1"),join(ctx.dir,"u2"))).code,2);assert.equal((await cmp(ctx,join(ctx.dir,"before"),join(ctx.dir,"u2"))).code,1);});});

test("evidence made without the .salt files can be compared only with --assume-same-salt",async()=>{await withMock(async ctx=>{
  await setup(ctx);await take(ctx,join(ctx.dir,"after"),join(ctx.dir,"before"));rmSync(join(ctx.dir,"before",".salt"));rmSync(join(ctx.dir,"after",".salt"));
  assert.equal((await cmp(ctx,join(ctx.dir,"before"),join(ctx.dir,"after"))).code,2);
  assert.equal((await cmp(ctx,join(ctx.dir,"before"),join(ctx.dir,"after"),"--assume-same-salt")).code,0);});});

// ---- activation, rollback polling, runtime confirmation ------------------------------------------------------------
test("stateful sequence: upload leaves traffic alone, activation is confirmed by polling, rollback restores the first version",async()=>{await withMock(async ctx=>{
  await setup(ctx);ctx.S.lag=3;const v1=ctx.S.versions[0].id;const v2=await upload(ctx);
  assert.equal((await fetch(ctx.base+"/__state").then(r=>r.json())).result.active,v1);   // an upload does not change traffic
  const d=await activate(ctx,v2);assert.equal(d.code,0,d.out);assert.match(d.out,/DEPLOYED and VERIFIED/);
  assert.equal((await fetch(ctx.base+"/__state").then(r=>r.json())).result.active,v2);
  const r=await rollback(ctx,v1);assert.equal(r.code,0,r.out);assert.match(r.out,/ROLLBACK DEPLOYMENT VERIFIED/);
  await take(ctx,join(ctx.dir,"rb"),join(ctx.dir,"before"));assert.equal((await cmp(ctx,join(ctx.dir,"before"),join(ctx.dir,"rb"),"--expect-active",v1)).code,0);});});

test("a deployment the platform never applies is reported NOT CONFIRMED after the bounded wait",async()=>{await withMock(async ctx=>{
  await setup(ctx);const v2=await upload(ctx);ctx.S.ignoreDeploy=true;const d=await activate(ctx,v2);assert.equal(d.code,1,d.out);assert.match(d.out,/NOT CONFIRMED/);assert.doesNotMatch(d.out,/VERIFIED: active/);});});

test("rollback runtime confirmation waits for propagation (second rollback returned the old code late)",async()=>{await withMock(async ctx=>{
  await setup(ctx);const v1=ctx.S.versions[0].id;const v2=await upload(ctx);ctx.S.versions[0].msg="v1";ctx.S.versions[1].msg="v2";
  assert.equal((await activate(ctx,v2)).code,0);ctx.S.rtOld=v2;ctx.S.rtLag=4;ctx.S.rtCalls=0;
  const r=await rollback(ctx,v1,["--url",ctx.base+"/rt","--expect","response of v1"]);assert.equal(r.code,0,r.out);assert.match(r.out,/RUNTIME CONFIRMED after [2-9]/);});});

test("rollback whose runtime never returns the expected text fails with RUNTIME NOT CONFIRMED",async()=>{await withMock(async ctx=>{
  await setup(ctx);const v1=ctx.S.versions[0].id;const v2=await upload(ctx);ctx.S.versions[0].msg="v1";ctx.S.versions[1].msg="v2";
  assert.equal((await activate(ctx,v2)).code,0);ctx.S.rtOld=v2;ctx.S.rtLag=100000;ctx.S.rtCalls=0;
  const r=await rollback(ctx,v1,["--url",ctx.base+"/rt","--expect","response of v1"]);assert.equal(r.code,1,r.out);assert.match(r.out,/RUNTIME NOT CONFIRMED/);});});

test("rollback guards: already active, unknown id, wrong confirmation, url without expect, non-https url",async()=>{await withMock(async ctx=>{
  await setup(ctx);const v1=ctx.S.versions[0].id;await upload(ctx);
  assert.match((await rollback(ctx,v1)).out,/already the active|latest uploaded/);   // v1 is active; the latest-uploaded rule does not apply to rollbacks
  assert.match((await rollback(ctx,randomUUID())).out,/not in this Worker's version list|already/);
  assert.match((await dep(ctx,["--rollback",ctx.S.versions[1].id],"no\n")).out,/not confirmed/);
  assert.match((await dep(ctx,["--rollback",ctx.S.versions[1].id,"--url","https://example.invalid"],"")).out,/together/);
  assert.match((await dep(ctx,["--rollback",ctx.S.versions[1].id,"--url","http://evil.example","--expect","x"],"")).out,/https/);});});

test("a dashboard edit after the rollback re-activates another version and is caught by --expect-active",async()=>{await withMock(async ctx=>{
  await setup(ctx);const v1=ctx.S.versions[0].id;const v2=await upload(ctx);assert.equal((await activate(ctx,v2)).code,0);assert.equal((await rollback(ctx,v1)).code,0);
  await fetch(ctx.base+"/__dash_edit");   // the owner edits a variable in the dashboard: a new version is built from the latest uploaded one and deployed
  await take(ctx,join(ctx.dir,"after"),join(ctx.dir,"before"));
  const c=await cmp(ctx,join(ctx.dir,"before"),join(ctx.dir,"after"),"--expect-active",v1);assert.equal(c.code,1,c.out);assert.match(c.out,/expected/);});});

test("cron drift is not restored by a rollback and is reported as a difference",async()=>{await withMock(async ctx=>{
  await setup(ctx);const v1=ctx.S.versions[0].id;const v2=await upload(ctx);await activate(ctx,v2);await fetch(ctx.base+"/__cron");await rollback(ctx,v1);
  await take(ctx,join(ctx.dir,"after"),join(ctx.dir,"before"));const c=await cmp(ctx,join(ctx.dir,"before"),join(ctx.dir,"after"));
  assert.equal(c.code,1,c.out);assert.match(c.out,/DIFFERS\s+schedules\.json/);});});

// ---- activation binding to the upload evidence ------------------------------------------------------------------------
test("activation refuses: no evidence, unrelated id, changed bundle, unrelated staged version, changed active version",async()=>{await withMock(async ctx=>{
  await setup(ctx);
  assert.match((await activate(ctx,randomUUID())).out,/no upload-evidence/);
  const v2=await upload(ctx);
  assert.match((await activate(ctx,randomUUID())).out,/unrelated version/);
  writeFileSync(join(ctx.dir,"b.mjs"),"changed");assert.match((await activate(ctx,v2)).out,/bundle file now hashes/);writeFileSync(join(ctx.dir,"b.mjs"),"export default{fetch(){return new Response('x')}}");
  await fetch(ctx.base+"/__stage");assert.match((await activate(ctx,v2)).out,/not the latest uploaded/);});
  await withMock(async ctx=>{await setup(ctx);const v2=await upload(ctx);const st=await fetch(ctx.base+"/__stage").then(r=>r.json());ctx.S.active=st.result.id;
    assert.match((await activate(ctx,v2)).out,/active version changed since the upload/);});});

test("upload refuses while the latest uploaded version is not the active one",async()=>{await withMock(async ctx=>{
  await setup(ctx);await fetch(ctx.base+"/__stage?d1=other");const r=await dep(ctx,["--apply"],`UPLOAD ${NAME}\n`);assert.equal(r.code,1);assert.match(r.out,/not the active one.*differ/);});});

// ---- no secrets, no production targets ------------------------------------------------------------------------------
test("no token and no variable value is written to any snapshot file or printed",async()=>{await withMock(async ctx=>{
  await setup(ctx);const v2=await upload(ctx);const d=await activate(ctx,v2);
  assert.ok(!d.out.includes(TOKEN));
  for(const f of readdirSync(join(ctx.dir,"before")).filter(f=>f!==".salt")){const t=readFileSync(join(ctx.dir,"before",f),"utf8");assert.ok(!t.includes(TOKEN)&&!t.includes('"hello"'),f);}});});

test("the production Worker is never addressed through a test API base, and a non-local base is refused",async()=>{await withMock(async ctx=>{
  await setup(ctx);
  const a=await run("deploy-inherit.mjs",[ACCT,"quorum-ai",join(ctx.dir,"b.mjs"),join(ctx.dir,"before","settings.json")],{cwd:ctx.dir,env:{QUORUM_TEST_API_BASE:ctx.base}});assert.equal(a.code,1);
  const b=await run("deploy-inherit.mjs",[ACCT,NAME,join(ctx.dir,"b.mjs"),join(ctx.dir,"before","settings.json")],{cwd:ctx.dir,env:{DEPLOY_TEST:"1",QUORUM_TEST_API_BASE:"https://example.invalid"}});assert.match(b.out,/may only be http:\/\/127\.0\.0\.1/);});});

test("second cycle: a new upload after a rollback is allowed only while the latest version carries the active version's bindings",async()=>{await withMock(async ctx=>{
  await setup(ctx);const v1=ctx.S.versions[0].id;const v2=await upload(ctx);assert.equal((await activate(ctx,v2)).code,0);assert.equal((await rollback(ctx,v1)).code,0);
  const up=await dep(ctx,["--apply"],`UPLOAD ${NAME}\n`);assert.equal(up.code,0,up.out);assert.match(up.out,/identical, so inheritance is safe/);
  const v3=evidence(ctx).versionId;assert.notEqual(v3,v2);const d=await activate(ctx,v3);assert.equal(d.code,0,d.out);assert.match(d.out,/DEPLOYED and VERIFIED/);
  assert.equal((await rollback(ctx,v1)).code,0);});
  await withMock(async ctx=>{await setup(ctx);const v1=ctx.S.versions[0].id;const v2=await upload(ctx);await activate(ctx,v2);await rollback(ctx,v1);ctx.latest().d1="drifted-db";
    const up=await dep(ctx,["--apply"],`UPLOAD ${NAME}\n`);assert.equal(up.code,1);assert.match(up.out,/bindings differ/);});});
