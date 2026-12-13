import test from "node:test";import assert from "node:assert/strict";
import worker,{ctRewrite} from "./worker.mjs";
import {CT_REDIRECT,ctraderRoute} from "./ctrader.mjs";
const origin=new URL(CT_REDIRECT).origin;
const env={QUORUM_CT_ENABLED:"yes",QUORUM_CT_LOG_REDACTION_VERIFIED:"yes",QUORUM_CT_CLIENT_ID:"fixture-id",QUORUM_CT_CLIENT_SECRET:"fixture-secret",QUORUM_CT_VAULT_KEY:"A".repeat(43)};
const rows=[];const db={prepare(sql){return {bind:(...a)=>({run:async()=>{rows.push([sql,a]);return {meta:{changes:1}}},first:async()=>null})}}};
const start=(h={})=>new Request(origin+"/api/ctrader/start",{method:"POST",headers:{Origin:origin,"X-Quorum-CT-Start":"1",...h}});
const owner=async()=>true;
async function viaRoute(req,e=env){return ctRewrite(req,await ctraderRoute(req,{...e,RESEARCH_DB:db},null,owner));}
const pageCsp=async(p)=>(await worker.fetch(new Request(origin+p),{})).headers.get("Content-Security-Policy");

test("fetch-started authorization returns the fixed Spotware consent URL as JSON with a one-use Secure state cookie",async()=>{
  rows.length=0;const r=await viaRoute(start());assert.equal(r.status,200);const j=await r.json();
  assert.equal(j.status,"CT_CONSENT_READY");assert.equal(j.trading_enabled,false);
  const u=new URL(j.consent_url);assert.equal(u.origin+u.pathname,"https://id.ctrader.com/my/settings/openapi/grantingaccess/");
  assert.equal(u.searchParams.get("scope"),"accounts");assert.equal(u.searchParams.get("redirect_uri"),CT_REDIRECT);assert.equal(u.searchParams.get("client_id"),"fixture-id");
  assert.ok(!j.consent_url.includes("fixture-secret"));assert.ok(!JSON.stringify(j).includes(env.QUORUM_CT_VAULT_KEY));
  const state=u.searchParams.get("state"),c=r.headers.get("Set-Cookie");
  assert.match(state,/^[A-Za-z0-9_-]{43}$/);assert.ok(c.startsWith("__Host-quorum-ct-state="+state+";"));for(const a of ["Secure","HttpOnly","SameSite=Lax","Max-Age=300","Path=/"])assert.ok(c.includes(a),a);
  assert.ok(rows.some(([sql])=>/quorum_ct_oauth/.test(sql)));   // only a hash of the state is stored
  assert.ok(!rows.some(([,a])=>a.includes(state)));assert.equal(r.headers.get("Cache-Control"),"no-store");
});
test("start rejects wrong origin, non-owner and missing configuration; cross-site fetch metadata is refused by the worker",async()=>{
  assert.equal((await ctraderRoute(start({Origin:"https://evil.example"}),{...env,RESEARCH_DB:db},null,owner)).status,403);
  assert.equal((await ctraderRoute(start(),{...env,RESEARCH_DB:db},null,async()=>false)).status,403);
  assert.equal((await ctraderRoute(start(),{QUORUM_CT_ENABLED:"no",RESEARCH_DB:db},null,owner)).status,503);
  const w=await worker.fetch(start({"Sec-Fetch-Site":"cross-site"}),{...env,RESEARCH_DB:db});assert.equal(w.status,403);
});
test("without the custom header the route keeps its original redirect behaviour (no new surface)",async()=>{
  const req=new Request(origin+"/api/ctrader/start",{method:"POST",headers:{Origin:origin}});const r=await viaRoute(req);assert.equal(r.status,303);assert.ok(r.headers.get("Location").startsWith("https://id.ctrader.com/"));
});
test("a rewrite never emits a non-Spotware consent URL",()=>{
  const bad=new Response(null,{status:303,headers:{Location:"https://evil.example/x","Set-Cookie":"a=b"}});
  const r=ctRewrite(start(),bad);assert.equal(r.status,503);
});
test("successful callback lands on the classic dashboard, which contains the Health section",()=>{
  const r=ctRewrite(new Request(origin+"/api/ctrader/callback?x=1"),new Response(null,{status:303,headers:{Location:"/dashboard#health","Set-Cookie":"c=; Max-Age=0"}}));
  assert.equal(r.headers.get("Location"),"/dashboard/classic#health");assert.equal(r.headers.get("Set-Cookie"),"c=; Max-Age=0");
});
test("CSP stays restrictive and the Connect button needs no form: form-action none, fetch with redirect:'error', fixed Spotware prefix",async()=>{
  for(const p of ["/dashboard","/dashboard/classic","/advisory"]){const c=await pageCsp(p);assert.match(c,/form-action 'none'/);assert.match(c,/default-src 'none'/);assert.match(c,/connect-src 'self'/);assert.ok(!/form-action[^;]*(https|\*|self)/.test(c));}
  const html=await (await worker.fetch(new Request(origin+"/dashboard/classic"),{})).text();
  assert.ok(!/<form/i.test(html));assert.ok(html.includes('id="ctConnect"')&&html.includes("Connect cTrader"));
  const sc=html.match(/<script>([\s\S]*)<\/script>/)[1];new Function(sc);
  assert.ok(sc.includes("redirect:'error'"));assert.ok(sc.includes("X-Quorum-CT-Start"));assert.ok(sc.includes("https://id.ctrader.com/my/settings/openapi/grantingaccess/"));assert.ok(sc.includes("window.location.assign"));
  assert.ok(!/innerHTML|insertAdjacentHTML|document\.write|eval\(/.test(html));
});
test("page script drives the button: disabled unless ready, navigates only to the Spotware URL, never to anything else",async()=>{
  const html=await (await worker.fetch(new Request(origin+"/dashboard/classic"),{})).text();const sc=html.match(/<script>([\s\S]*)<\/script>/)[1];
  const a=sc.indexOf("const CT_OK="),b=sc.indexOf("ctLoad();",a)+"ctLoad();".length;assert.ok(a>0&&b>a);const code=sc.slice(a,b);
  const vm=await import("node:vm");
  const run=async(status,startBody)=>{const els=new Map(),el=id=>{if(!els.has(id))els.set(id,{disabled:false,hidden:true,l:{},addEventListener(e,f){this.l[e]=f}});return els.get(id)};
    const nav=[],fetches=[],log=[];
    const sandbox={$:el,text:(id,v)=>log.push([id,v]),pairs:(id,x)=>log.push([id,x]),clean:x=>x,empty:(id,m)=>log.push([id,m]),
      window:{location:{assign:u=>nav.push(u)}},
      fetch:async(u,o)=>{fetches.push([u,o]);if(u==="/api/ctrader/status")return {ok:true,json:async()=>({status})};return {ok:startBody!==null,json:async()=>startBody}}};
    vm.runInNewContext(code,sandbox);await new Promise(r=>setTimeout(r,10));return {els,nav,fetches,log};};
  const good={consent_url:"https://id.ctrader.com/my/settings/openapi/grantingaccess/?state=x"};
  let m=await run("AWAITING_OWNER_CONSENT",good);assert.equal(m.els.get("ctConnect").disabled,false);
  await m.els.get("ctConnect").l.click();await new Promise(r=>setTimeout(r,10));
  const call=m.fetches.find(f=>f[0]==="/api/ctrader/start");assert.equal(call[1].method,"POST");assert.equal(call[1].redirect,"error");assert.equal(call[1].headers["X-Quorum-CT-Start"],"1");assert.deepEqual(m.nav,[good.consent_url]);
  m=await run("REAUTHORIZATION_REQUIRED",good);assert.equal(m.els.get("ctConnect").disabled,false);
  m=await run("AWAITING_OWNER_CONSENT",{consent_url:"https://evil.example/steal"});await m.els.get("ctConnect").l.click();await new Promise(r=>setTimeout(r,10));assert.deepEqual(m.nav,[]);assert.equal(m.els.get("ctConnect").disabled,false);
  m=await run("AWAITING_OWNER_CONSENT",null);await m.els.get("ctConnect").l.click();await new Promise(r=>setTimeout(r,10));assert.deepEqual(m.nav,[]);
  for(const st of ["VIEW_ONLY_DEMO_VERIFIED","AUTHORIZATION_IN_PROGRESS","AWAITING_APPROVAL_AND_SECURE_CONFIGURATION","CT_SCHEMA_UNAVAILABLE"]){m=await run(st,null);assert.equal(m.els.get("ctConnect").disabled,true,st);}
});
