import test from "node:test";import assert from "node:assert/strict";
import {circuitDecision} from "./worker.mjs";
test("rate limits pause at most 30 minutes however long the streak, so no multi-hour holes",()=>{
  let g=null;for(let i=0;i<12;i++)g=circuitDecision(g,"DERIV_UPGRADE_HTTP_429",1000);
  assert.equal(g.failures,12);assert.equal(g.nextProbe,1000+1800);
});
test("the first rate limit pauses five minutes and doubles",()=>{
  const a=circuitDecision(null,"DERIV_API_RateLimit",0);assert.equal(a.nextProbe,300);
  assert.equal(circuitDecision(a,"DERIV_API_RateLimit",300).nextProbe,300+600);
});
test("a provider Retry-After longer than the cap is still honoured",()=>{
  assert.equal(circuitDecision(null,"DERIV_UPGRADE_HTTP_429",0,7200).nextProbe,7200);
});
test("access denied still backs off for hours",()=>{
  let g=null;for(let i=0;i<6;i++)g=circuitDecision(g,"DERIV_UPGRADE_HTTP_403",0);
  assert.equal(g.nextProbe,21600);
});
