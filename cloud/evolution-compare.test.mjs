import test from "node:test";
import assert from "node:assert/strict";
import {mutations,compare,readiness} from "./evolution-compare.mjs";
const p={id:"base",family:"DONCHIAN",threshold:1,stop:1,target:1.5,maxBars:6,mtf:false};
test("mutations preserve parent and vary one parameter",()=>{
 const a=mutations(p);assert.equal(a.length,6);assert.equal(p.stop,1);
 for(const v of a)assert.equal(["threshold","stop","target"].filter(k=>v[k]!==p[k]).length,1);
});
test("invalid samples rejected",()=>assert.throws(()=>compare([],300,p,[],100)));
test("readiness fails closed and never enables execution",()=>{
 assert.equal(readiness({}).status,"NOT_READY");
 const e=Object.fromEntries(readiness({}).blockers.map(k=>[k,true]));
 assert.equal(readiness(e).status,"REVIEW_ELIGIBLE");
 assert.equal(readiness(e).executionEnabled,false);
});
