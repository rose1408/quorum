// Batch 5: structural/lookahead audit of the executable MTF and SMC definitions. A causal definition gives the same signal for candle i
// whether or not later candles exist. We compare signals computed on a prefix with signals computed on the full series, and then with the
// future replaced by random noise. Any difference before the cut is hindsight.
import test from "node:test";import assert from "node:assert/strict";import {readFileSync} from "node:fs";
import {asiaSignals,stallSignals,hypershotSignals,fvgStep,h1Bars,h1Trend,trendAt} from "./vta.mjs";
const fx=JSON.parse(readFileSync(new URL("./fixtures/vta-synthetic.json",import.meta.url)));
const m5=fx.m5.map(([ts,open,high,low,close])=>({ts,open,high,low,close}));
const toM15=a=>{const out=[];for(const x of a){const b=Math.floor(x.ts/900)*900,l=out[out.length-1];if(l&&l.ts===b){l.high=Math.max(l.high,x.high);l.low=Math.min(l.low,x.low);l.close=x.close;}else out.push({...x,ts:b});}return out;};
const noisy=(a,from)=>{let s=12345;const r=()=>(s=(s*1103515245+12345)%2147483648)/2147483648;
  return a.map((c,i)=>i<from?c:{ts:c.ts,open:c.open*(1+(r()-.5)*.05),high:c.high*1.03,low:c.low*0.97,close:c.close*(1+(r()-.5)*.05)});};
const keyed=(sigs,c,cut)=>sigs.filter(s=>c[s.i??0].ts<cut).map(s=>[c[s.i].ts,s.side,s.stop,s.risk]);

for(const [name,fn,src] of [["stall",stallSignals,m5],["hypershot",hypershotSignals,m5],["asia",asiaSignals,toM15(m5)]]){
  test(name+": signals before a cut do not depend on later candles",()=>{
    const cut=Math.floor(src.length*0.6),t=src[cut].ts;
    const a=src.slice(0,cut),tr=h1Trend(h1Bars(src.slice(0,cut))),trFull=h1Trend(h1Bars(src));
    const prefix=keyed(fn(a,tr),a,t-3600*3),full=keyed(fn(src,trFull),src,t-3600*3),alt=(()=>{const n=noisy(src,cut);return keyed(fn(n,h1Trend(h1Bars(n))),n,t-3600*3);})();
    assert.ok(full.length>0,"fixture must contain signals before the cut for this test to mean anything");
    assert.deepEqual(prefix,full);assert.deepEqual(alt,full);
  });
}
test("fvg: zones, signals and state at the cut do not depend on later candles",()=>{
  const cut=Math.floor(m5.length*0.6),a=fvgStep(null,m5.slice(0,cut)),full=fvgStep(null,m5),noisyFuture=fvgStep(null,noisy(m5,cut));
  const upto=m5[cut-1].ts;
  const pick=r=>r.signals.filter(s=>s.ts<=upto).map(s=>[s.ts,s.side,s.stop]);
  assert.deepEqual(pick(a),pick(full));assert.deepEqual(pick(noisyFuture),pick(full));
});
test("fvg: feeding candles one at a time equals feeding them in one batch (incremental state is causal)",()=>{
  let st=null;const sigs=[];for(const c of m5){const r=fvgStep(st,[c]);st=r.state;sigs.push(...r.signals);}
  assert.deepEqual(sigs.map(s=>[s.ts,s.side,s.stop]),fvgStep(null,m5).signals.map(s=>[s.ts,s.side,s.stop]));
});
test("H1 trend used at time t is the last H1 bar CLOSED at or before t (never the forming hour)",()=>{
  const h1=h1Bars(m5),tr=h1Trend(h1);const t=h1[250].ts+1800;           // half way through hour 250
  const dir=trendAt(tr,t);assert.equal(dir,tr.dir[249]);                // hour 249 is the last closed one
});
