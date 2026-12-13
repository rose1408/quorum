import test from "node:test";import assert from "node:assert/strict";
import {ctProbe} from "./worker.mjs";
import {CT_REDIRECT} from "./ctrader.mjs";
const origin=new URL(CT_REDIRECT).origin,NOW=1797130000;
const env={QUORUM_CT_ENABLED:"yes",QUORUM_CT_LOG_REDACTION_VERIFIED:"yes",QUORUM_CT_CLIENT_ID:"fixture-id",QUORUM_CT_CLIENT_SECRET:"fixture-secret",QUORUM_CT_VAULT_KEY:"A".repeat(43)};
const tokens={accessToken:"AT-SECRET",refreshToken:"RT-SECRET",expiresAt:NOW+86400,account:2639956,symbol:77};
const vault=async(e,op)=>op(tokens);const yes=async()=>true;
const get=(h={})=>new Request(origin+"/api/ctrader/probe",{headers:h});
const post=(b,h={})=>new Request(origin+"/api/ctrader/probe",{method:"POST",body:JSON.stringify(b),headers:h});
test("identity probe masks the account and never returns tokens",async()=>{
  const r=await ctProbe(get(),env,null,yes,vault,null,NOW),t=await r.text(),j=JSON.parse(t);
  assert.equal(r.status,200);assert.equal(j.account_suffix,"9956");assert.equal(j.symbol_id,77);assert.equal(j.token_expires_in_s,86400);assert.equal(j.refresh_token_present,true);assert.equal(j.trading_enabled,false);
  for(const x of ["AT-SECRET","RT-SECRET","2639956"])assert.ok(!t.includes(x));assert.equal(r.headers.get("Cache-Control"),"no-store");
});
test("history probe is bounded, read-only and passes the vault account/symbol to the allowlisted session",async()=>{
  let seen;const session=async(e,t,op)=>{seen=op;return [[1797000000,1,2,0.5,1.5,null]]};
  const r=await ctProbe(post({from:1797000000,to:1797000000+300*100}),env,null,yes,vault,session,NOW),j=await r.json();
  assert.equal(r.status,200);assert.equal(j.count,1);assert.equal(seen.kind,"history");assert.equal(seen.account,2639956);assert.equal(seen.symbol,77);assert.equal(seen.now,NOW);assert.ok(!JSON.stringify(j).includes("SECRET"));
});
test("probe rejects bad ranges, non-owner, cross-site, disabled config and unsupported methods",async()=>{
  const s=async()=>{throw Error("must not be called")};
  for(const b of [{},{from:1797000000,to:1797000000+300*501},{from:1797000001,to:1797000300},{from:1797000000,to:1797000000+300*2000},{from:NOW,to:NOW+3000},{from:-300,to:300}])assert.equal((await ctProbe(post(b),env,null,yes,vault,s,NOW)).status,400);
  assert.equal((await ctProbe(get(),env,null,async()=>false,vault,s,NOW)).status,403);
  assert.equal((await ctProbe(get({"Sec-Fetch-Site":"cross-site"}),env,null,yes,vault,s,NOW)).status,403);
  assert.equal((await ctProbe(get(),{...env,QUORUM_CT_ENABLED:"no"},null,yes,vault,s,NOW)).status,503);
  assert.equal((await ctProbe(new Request(origin+"/api/ctrader/probe",{method:"PUT"}),env,null,yes,vault,s,NOW)).status,405);
});
test("errors surface only sanitized CT_ codes",async()=>{
  const bad=async()=>{throw Error("token=AT-SECRET leaked")};
  const r=await ctProbe(post({from:1797000000,to:1797000300}),env,null,yes,vault,bad,NOW),t=await r.text();
  assert.equal(r.status,503);assert.ok(!t.includes("AT-SECRET"));assert.match(t,/CT_PROBE_FAILED/);
});
test("identity request returns only masked suffixes",async()=>{
  const session=async(e,t,op)=>{assert.equal(op.kind,"identity");return {account:2639956,login:2697513,symbol:2448}};
  const r=await ctProbe(post({identity:true}),env,null,yes,vault,session,NOW),t=await r.text(),j=JSON.parse(t);
  assert.equal(j.status,"CT_PROBE_LIVE_IDENTITY");assert.equal(j.login_suffix,"7513");assert.equal(j.account_suffix,"9956");assert.ok(!t.includes("2697513")&&!t.includes("SECRET"));
});
test("shape request passes shape flag to the allowlisted session and returns only what it gives",async()=>{
  const session=async(e,t,op)=>{assert.equal(op.shape,true);return {shape:{n:3,has_more:true}}};
  const r=await ctProbe(post({shape:true,from:1797000000,to:1797000300}),env,null,yes,vault,session,NOW),j=await r.json();
  assert.equal(j.status,"CT_PROBE_SHAPE");assert.equal(j.shape.n,3);
});
