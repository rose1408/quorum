import test from "node:test";import assert from "node:assert/strict";import {readFileSync} from "node:fs";
import {stepQSignals,stepQPlan} from "./stepq.mjs";
const load=n=>{const j=JSON.parse(readFileSync(new URL("./fixtures/"+n,import.meta.url)));return {candles:j.candles.map(([ts,open,high,low,close])=>({ts,open,high,low,close})),signals:j.signals,plans:j.plans};};
const near=(a,b)=>Math.abs(a-b)<=1e-9*Math.max(1,Math.abs(b));
for(const name of ["stepq_real.json","stepq_real2.json"]){
  test("Step Q decisions match the Python engine on "+name,()=>{
    const {candles,signals}=load(name),got=stepQSignals(candles),mine=[];
    got.forEach((g,k)=>{if(g)mine.push([k,g.side]);});
    assert.deepEqual(mine,signals);assert.ok(signals.length>50);});
  test("Step Q trade plans match the Python engine on "+name,()=>{
    const {candles,plans}=load(name),sig=stepQSignals(candles);
    for(const [k,side,entry,stop,tp1,share,trail] of plans){const p=stepQPlan(candles,sig,k);
      assert.equal(p.side,side);for(const [a,b,label] of [[p.entry,entry,"entry"],[p.stop,stop,"stop"],[p.tp1,tp1,"tp1"],[p.tp1Share,share,"share"],[p.trail,trail,"trail"]])assert.ok(near(a,b),label+" at "+k+": "+a+" vs "+b);}});
}
test("a Step Q decision never changes when later candles are cut off",()=>{
  const {candles}=load("stepq_real.json"),full=stepQSignals(candles);
  for(const cut of [1500,3000,4500]){const part=stepQSignals(candles.slice(0,cut));
    assert.deepEqual(part.map(x=>x&&x.side),full.slice(0,cut).map(x=>x&&x.side));}});
test("Step Q stops and first targets sit on the correct sides",()=>{
  const {candles}=load("stepq_real.json"),sig=stepQSignals(candles);
  for(let k=0;k<candles.length;k++){const p=stepQPlan(candles,sig,k);if(!p)continue;
    assert.ok(p.side>0?p.stop<p.entry&&p.tp1>p.entry:p.stop>p.entry&&p.tp1<p.entry);}
  assert.equal(stepQPlan(candles,sig,0),null);});
