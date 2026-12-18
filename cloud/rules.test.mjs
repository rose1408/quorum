import test from "node:test";import assert from "node:assert/strict";import {readFileSync} from "node:fs";
import {fusionSignals,fusionPlan,RMA,EMA} from "./rules.mjs";
const load=n=>{const j=JSON.parse(readFileSync(new URL("./fixtures/"+n,import.meta.url)));return {candles:j.candles.map(([ts,open,high,low,close])=>({ts,open,high,low,close})),signals:j.signals};};
for(const name of ["fusion_real.json","fusion_real2.json"]) test("Fusion decisions match the Python engine on "+name,()=>{
  const {candles,signals}=load(name),got=fusionSignals(candles);
  const mine=[];got.forEach((g,k)=>{if(g)mine.push([k,g.side,g.source,g.stopMult]);});
  assert.deepEqual(mine,signals);assert.ok(signals.length>50);
});
test("a decision never changes when later candles are cut off",()=>{
  const {candles}=load("fusion_real.json"),full=fusionSignals(candles);
  for(const cut of [1500,3000,4500]){const part=fusionSignals(candles.slice(0,cut));
    assert.deepEqual(part.map(x=>x&&x.side+x.source),full.slice(0,cut).map(x=>x&&x.side+x.source));}
});
test("the plan puts the stop and first target on the correct sides",()=>{
  const {candles}=load("fusion_real.json"),sig=fusionSignals(candles),k=sig.findIndex(x=>x&&x.side===1),j=sig.findIndex(x=>x&&x.side===-1);
  const a=fusionPlan(candles,sig,k),b=fusionPlan(candles,sig,j);
  assert.ok(a.stop<a.entry&&a.tp1>a.entry&&b.stop>b.entry&&b.tp1<b.entry);assert.equal(fusionPlan(candles,sig,0),null);
});
test("RMA and EMA start the way TradingView does",()=>{
  const r=new RMA(3);assert.ok(Number.isNaN(r.update(3))&&Number.isNaN(r.update(6)));assert.equal(r.update(9),6);assert.equal(r.update(12),8);
  const e=new EMA(3);assert.equal(e.update(10),10);assert.equal(e.update(20),15);
});
test("synthetic fixture 2 exercises the volatility-breakout source on both sides, with the wider breakout stop",()=>{
  const {candles,signals}=load("fusion_real2.json"),sig=fusionSignals(candles);
  const br=signals.filter(s=>s[2]==="BREAKOUT");assert.ok(br.some(s=>s[1]===1)&&br.some(s=>s[1]===-1)&&br.length>=10);
  assert.ok(br.every(s=>s[3]===2));
  for(const s of br.slice(0,6)){const p=fusionPlan(candles,sig,s[0]);assert.ok(p.side===1?p.stop<p.entry&&p.tp1>p.entry:p.stop>p.entry&&p.tp1<p.entry);}
});
