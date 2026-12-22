import test from "node:test";
import assert from "node:assert/strict";
import worker,{authorizeOwnerRequest} from "./worker.mjs";
const env={QUORUM_ACCESS_ISSUER:"https://test-team.cloudflareaccess.com",QUORUM_ACCESS_AUD:"test-audience",QUORUM_OWNER_EMAIL:"owner@example.test"};
const request=new Request("https://example.test/api/research");
const context=(aud,email)=>({access:{aud,async getIdentity(){return {email}}}});
test("native Access context authorizes exact application and owner without JWKS fetch",async()=>assert.equal(await authorizeOwnerRequest(request,env,context(env.QUORUM_ACCESS_AUD,env.QUORUM_OWNER_EMAIL)),true));
test("native Access rejects wrong audience, wrong owner and missing identity",async()=>{
 for(const ctx of [context("wrong",env.QUORUM_OWNER_EMAIL),context(env.QUORUM_ACCESS_AUD,"other@example.test"),context(env.QUORUM_ACCESS_AUD,undefined),{access:{aud:env.QUORUM_ACCESS_AUD,async getIdentity(){throw Error("identity unavailable")}}}])
  assert.equal(await authorizeOwnerRequest(request,env,ctx),false);
});
test("spoofed identity headers without trusted context do not authorize",async()=>{
 const req=new Request(request.url,{headers:{"Cf-Access-Authenticated-User-Email":env.QUORUM_OWNER_EMAIL,"Cf-Access-Jwt-Assertion":"fake"}});
 assert.equal(await authorizeOwnerRequest(req,env,{}),false);
});
test("private route uses native context and blocks unauthorized database access",async()=>{
 let queries=0;
 const db={prepare(){queries++;return {bind(){return this},async all(){return {results:[]}}}}};
 const blocked=await worker.fetch(request,{...env,RESEARCH_DB:db},context("wrong",env.QUORUM_OWNER_EMAIL));
 assert.equal(blocked.status,403);assert.equal(queries,0);
 const allowed=await worker.fetch(request,{...env,RESEARCH_DB:db},context(env.QUORUM_ACCESS_AUD,env.QUORUM_OWNER_EMAIL));
 assert.equal(allowed.status,200);assert.equal(queries,23);  // +2: VTA paper-test summary and status (owner-only)assert.equal((await allowed.json()).trading_enabled,false);
});
