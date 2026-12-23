import test from "node:test";import assert from "node:assert/strict";import {readFileSync,existsSync} from "node:fs";
import {asiaSignals,stallSignals,hypershotSignals,h1Bars,h1Trend,h1TrendStep,trendAt,runPaper,openTrade,stepTrade,VTA_TESTS} from "./vta.mjs";

const loadFixture=path=>{const j=JSON.parse(readFileSync(path));return {...j,m5:j.m5.map(([ts,open,high,low,close])=>({ts,open,high,low,close}))};};
const toM15=m5=>{const out=[];for(const x of m5){const b=Math.floor(x.ts/900)*900,last=out[out.length-1];
  if(last&&last.ts===b){last.high=Math.max(last.high,x.high);last.low=Math.min(last.low,x.low);last.close=x.close;}else out.push({ts:b,open:x.open,high:x.high,low:x.low,close:x.close});}return out;};
const near=(a,b,tol=1e-6)=>Math.abs(a-b)<=tol*Math.max(1,Math.abs(b));

function compare(fx,label,{minSignals=10}={}){
  const m5=fx.m5,m15=toM15(m5),trend=h1Trend(h1Bars(m5).concat([]));
  const got={vta_momentum_stall:[stallSignals(m5,trend),m5],vta_hypershot:[hypershotSignals(m5,trend),m5],vta_asia_breakout:[asiaSignals(m15,trend),m15]};
  for(const [rule,[sigs,candles]] of Object.entries(got)){
    test(`${VTA_TESTS[rule].label}: signals match the Python study (${label})`,()=>{
      const mine=sigs.map(s=>({epoch:candles[s.i].ts,side:s.side,risk:s.risk})),ref=fx.signals[rule];
      assert.equal(mine.length,ref.length,`${rule}: ${mine.length} vs ${ref.length} signals`);
      mine.forEach((m,k)=>{assert.equal(m.epoch,ref[k].epoch);assert.equal(m.side,ref[k].side);assert.ok(near(m.risk,ref[k].risk),`${rule} risk at ${m.epoch}: ${m.risk} vs ${ref[k].risk}`);});
      assert.ok(ref.length>=minSignals,`${rule}: only ${ref.length} reference signals`);});
    test(`${VTA_TESTS[rule].label}: paper trades match the study's simulator (${label})`,()=>{
      const {trades}=runPaper(rule,candles,sigs),ref=fx.trades[rule];
      assert.equal(trades.length,ref.length,`${rule}: ${trades.length} vs ${ref.length} trades`);
      trades.forEach((t,k)=>{const x=ref[k];assert.equal(t.entry_epoch,x.entry_epoch);assert.equal(t.side,x.side);assert.equal(t.status,x.status,`${rule} exit at ${t.entry_epoch}`);
        assert.ok(near(t.r,x.r),`${rule} R at ${t.entry_epoch}: ${t.r} vs ${x.r}`);if(x.bars!==undefined)assert.equal(t.bars,x.bars);});});
  }
}
compare(loadFixture(new URL("./fixtures/vta-synthetic.json",import.meta.url)),"synthetic fixture");
// The owner's Exness history is never committed. When a local copy is present, the port is checked on it too.
const REAL=process.env.VTA_REAL_FIXTURE;
if(REAL&&existsSync(REAL))compare(loadFixture(REAL),"Exness XAUUSDm 2023-2026, local only",{minSignals:100});

test("the incremental H1 trend equals the batch trend",()=>{
  const fx=loadFixture(new URL("./fixtures/vta-synthetic.json",import.meta.url)),h1=h1Bars(fx.m5),batch=h1Trend(h1);
  let s=null;for(const b of h1)s=h1TrendStep(s,b,50,200,100000);
  assert.deepEqual(s.recent.map(r=>r[1]),batch.dir);assert.deepEqual(s.recent.map(r=>r[0]),batch.close);
  const t=h1[400].ts+1800;assert.equal(trendAt(s,t),trendAt(batch,t));});

test("signals never change when later candles are cut off",()=>{
  const {m5}=loadFixture(new URL("./fixtures/vta-synthetic.json",import.meta.url)),tr=h1Trend(h1Bars(m5));
  const full=hypershotSignals(m5,tr).concat(stallSignals(m5,tr)).map(s=>s.i+":"+s.side).sort();
  for(const cut of [8000,16000]){const part=hypershotSignals(m5.slice(0,cut),tr).concat(stallSignals(m5.slice(0,cut),tr)).map(s=>s.i+":"+s.side).sort();
    assert.deepEqual(part,full.filter(k=>Number(k.split(":")[0])<cut));}});

test("Asia stop limit: the stop never risks more than $9 and the target stays 1.5x the stop",()=>{
  const fx=loadFixture(new URL("./fixtures/vta-synthetic.json",import.meta.url)),m15=toM15(fx.m5),tr=h1Trend(h1Bars(fx.m5));
  const sigs=asiaSignals(m15,tr);for(const s of sigs)assert.ok(s.risk<=9+1e-9);
  const tight=asiaSignals(m15,tr,{stopCapPrice:2}),wide=asiaSignals(m15,tr,{stopCapPrice:0});
  assert.equal(tight.length,wide.length);assert.ok(tight.some(s=>s.capped),"a $2 limit must shorten some synthetic stops");
  tight.forEach((s,k)=>{assert.ok(near(s.risk,Math.min(2,wide[k].risk)));assert.ok(near(Math.abs(m15[s.i].close-s.stop),s.risk));});
  for(const s of tight){const t=openTrade("vta_asia_breakout",m15[s.i],s);assert.ok(near(Math.abs(t.target-t.entry),1.5*t.risk));assert.ok(t.fits_cap);}});

test("paper trade exits: stop before target in one candle, shorts on bid + cost, time exit at the open",()=>{
  const c0={ts:1767600000,open:100,high:100,low:100,close:100};
  let t=openTrade("vta_momentum_stall",c0,{side:1,stop:98,risk:2});
  const both=stepTrade(t,{ts:c0.ts+300,open:100,high:107,low:97,close:101});
  assert.equal(both.status,"SL");assert.ok(near(both.r,-1-0.25/2));
  let s=openTrade("vta_momentum_stall",c0,{side:-1,stop:102,risk:2});
  assert.equal(stepTrade(s,{ts:c0.ts+300,open:100,high:101.8,low:99,close:100}).status,"SL"); // 101.8 + 0.25 >= 102
  for(let k=1;k<96;k++)s=stepTrade(s,{ts:c0.ts+300*k,open:100,high:100.5,low:99.5,close:100});
  assert.equal(s.status,"OPEN");s=stepTrade(s,{ts:c0.ts+300*96,open:99,high:99.5,low:98.5,close:99});
  assert.equal(s.status,"TIME");assert.ok(near(s.r,-(99.25-100)/2));});
