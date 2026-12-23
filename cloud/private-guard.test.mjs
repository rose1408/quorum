import test from "node:test";import assert from "node:assert/strict";
import {requirePrivateRules,PrivateModuleMissing,NEUTRAL_STUB,bundleProblems,sha256Hex} from "./private-guard.mjs";
const good={fusionSignals(){},fusionPlan(){}};
test("a complete module passes",()=>assert.equal(requirePrivateRules(good,["fusionSignals","fusionPlan"]),good));
test("absent, partial and non-object modules fail closed with PRIVATE_MODULE_MISSING and no strategy work",()=>{
  for(const m of [undefined,null,"x",{}, {fusionSignals(){}}]){
    assert.throws(()=>requirePrivateRules(m,["fusionSignals","fusionPlan"]),e=>e instanceof PrivateModuleMissing&&e.code==="PRIVATE_MODULE_MISSING"&&e.strategyWorkDone===false);
  }
});
test("a neutral stub is refused unless it is an explicit test fixture run",()=>{
  const stub={marker:NEUTRAL_STUB,fusionSignals(){},fusionPlan(){}};
  assert.throws(()=>requirePrivateRules(stub,["fusionSignals"]),/NEUTRAL_STUB/);
  assert.equal(requirePrivateRules(stub,["fusionSignals"],{testFixtureRun:true}),stub);
});
test("the bundle gate passes on equal bytes and fails on a one-byte change",async()=>{
  const bytes=new TextEncoder().encode("bundle-bytes"),man={bundle:{sha256:await sha256Hex(bytes)}};
  assert.deepEqual(await bundleProblems(bytes,man),[]);
  const bad=bytes.slice();bad[0]^=1;
  assert.equal((await bundleProblems(bad,man)).length,1);
  assert.equal((await bundleProblems(bytes,{})).length,1);
});
