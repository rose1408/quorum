import test from "node:test";
import assert from "node:assert/strict";
import {initialExitPrices,advanceRunner} from "./xau-v105-exits.mjs";
test("long and short initial exit arithmetic",()=>{
 for(const side of [1,-1]){
 const s=initialExitPrices(side,2000,10,1.5);
 assert.equal(s.entryStop,2000-side*15);
 assert.equal(s.entryTP1,2000+side*13);
 assert.equal(s.tp1Filled,false);
 }
});
test("runner uses prior best and never loosens protection",()=>{
 for(const side of [1,-1]){
 let s=initialExitPrices(side,2000,10,1.5);
 const inputs={side,fill:2000,priorATR:10,high:2040,low:1960};
 s=advanceRunner(s,inputs);
 assert.equal(s.runnerStop,2000-side*15);
 s=advanceRunner(s,inputs);
 assert.equal(s.runnerStop,2000+side*5);
 const next=advanceRunner(s,{...inputs,priorATR:100});
 assert.equal(next.runnerStop,s.runnerStop);
 }
});
test("confirmed TP1 enables break-even, not merely a target touch",()=>{
 const s=initialExitPrices(1,2000,10,1.5);
 const inputs={side:1,fill:2000,priorATR:10,high:2014,low:1999,trailImmediately:false};
 assert.equal(advanceRunner(s,inputs).runnerStop,1985);
 assert.equal(advanceRunner({...s,tp1Filled:true},inputs).runnerStop,2000);
});
test("invalid inputs fail closed",()=>{
 assert.throws(()=>initialExitPrices(0,2000,10,1.5));
 assert.throws(()=>initialExitPrices(1,2000,0,1.5));
});
