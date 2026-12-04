import test from "node:test";
import assert from "node:assert/strict";
import {ownerAuthorized,automationAuthorized,authorizeOwnerRequest} from "./worker.mjs";
const env={QUORUM_ACCESS_ISSUER:"https://test-team.cloudflareaccess.com",QUORUM_ACCESS_AUD:"test-audience",QUORUM_OWNER_EMAIL:"owner@example.test"};
const keys=await crypto.subtle.generateKey({name:"RSASSA-PKCS1-v1_5",modulusLength:2048,publicExponent:new Uint8Array([1,0,1]),hash:"SHA-256"},true,["sign","verify"]);
const jwk={...await crypto.subtle.exportKey("jwk",keys.publicKey),kid:"test-key"};
const b64=x=>Buffer.from(x).toString("base64url");
async function token(overrides={},header={}){
 const h=b64(JSON.stringify({alg:"RS256",kid:"test-key",...header}));
 const p=b64(JSON.stringify({iss:env.QUORUM_ACCESS_ISSUER,aud:[env.QUORUM_ACCESS_AUD],email:env.QUORUM_OWNER_EMAIL,exp:Math.floor(Date.now()/1000)+300,...overrides}));
 const sig=await crypto.subtle.sign("RSASSA-PKCS1-v1_5",keys.privateKey,new TextEncoder().encode(h+"."+p));
 return h+"."+p+"."+b64(sig);
}
const req=t=>new Request("https://example.test/api/research",{headers:{"Cf-Access-Jwt-Assertion":t}});
const fetchKeys=async(url,opts)=>{assert.equal(url,env.QUORUM_ACCESS_ISSUER+"/cdn-cgi/access/certs");assert.equal(opts.redirect,"error");return Response.json({keys:[jwk]})};
test("signed owner JWT succeeds",async()=>assert.equal(await ownerAuthorized(req(await token()),env,fetchKeys),true));
test("wrong issuer audience owner or expiry denied",async()=>{for(const p of [{iss:"https://wrong.test"},{aud:["wrong"]},{email:"other@example.test"},{exp:1}])assert.equal(await ownerAuthorized(req(await token(p)),env,fetchKeys),false)});
test("tampered signature and missing JWKS denied",async()=>{const t=await token();const [h,p,s]=t.split(".");const bytes=Buffer.from(s,"base64url");bytes[0]^=1;assert.equal(await ownerAuthorized(req(h+"."+p+"."+b64(bytes)),env,fetchKeys),false);assert.equal(await ownerAuthorized(req(t),env,async()=>Response.json({keys:[]})),false)});
const CLIENT="abc123.access";
const svc=()=>token({email:undefined,common_name:CLIENT});
test("service token: passes only the automation check, never the owner check",async()=>{
  const t=await svc(),envA={...env,QUORUM_AUTOMATION_CLIENT_ID:CLIENT};
  assert.equal(await automationAuthorized(req(t),envA,fetchKeys),true);
  assert.equal(await ownerAuthorized(req(t),envA,fetchKeys),false);
  assert.equal(await authorizeOwnerRequest(req(t),envA,undefined),false,"the shared owner gate used by every other route refuses a service token");});
test("service token: wrong client id, missing configuration and the owner's own token are all refused for automation",async()=>{
  const t=await svc();
  assert.equal(await automationAuthorized(req(t),{...env,QUORUM_AUTOMATION_CLIENT_ID:"other.access"},fetchKeys),false);
  assert.equal(await automationAuthorized(req(t),env,fetchKeys),false,"unset QUORUM_AUTOMATION_CLIENT_ID denies");
  assert.equal(await automationAuthorized(req(await token()),{...env,QUORUM_AUTOMATION_CLIENT_ID:CLIENT},fetchKeys),false);
  assert.equal(await automationAuthorized(req(await token({common_name:CLIENT,exp:1})),{...env,QUORUM_AUTOMATION_CLIENT_ID:CLIENT},fetchKeys),false);});
test("service token: reaches only the three automation routes through the Worker",async()=>{
  const {default:w}=await import("./worker.mjs");const envA={...env,QUORUM_AUTOMATION_CLIENT_ID:CLIENT,RESEARCH_DB:{prepare(){const o={bind(){return o},async all(){return {results:[],meta:{}}},async first(){return null},async run(){return {meta:{}}}};return o;},async batch(){return [];}}};
  const orig=globalThis.fetch;globalThis.fetch=async()=>Response.json({keys:[jwk]});
  try{
    const t=await svc(),call=async(path,method="GET")=>(await w.fetch(new Request("https://q.test"+path,{method,headers:{"Cf-Access-Jwt-Assertion":t,"Content-Type":"application/json"},body:method==="POST"?"{}":undefined}),envA,{})).status;
    for(const p of ["/api/lab/overview","/lab","/api/lab/export?id=x","/api/evolution/status","/api/ctrader/status"])assert.equal(await call(p),403,p);
    for(const p of ["/api/lab/upload","/api/lab/control","/api/lab/outbox/test"])assert.equal(await call(p,"POST"),403,p);
    assert.notEqual(await call("/api/lab/outbox/pending"),403);assert.notEqual(await call("/api/lab/report/daily"),403);
  }finally{globalThis.fetch=orig;}});
