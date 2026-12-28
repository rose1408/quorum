import test from "node:test";import assert from "node:assert/strict";
import {fvgStep,VTA_TESTS} from "./vta.mjs";

// helper: one H1 hour of 12 M5 candles moving linearly from a to b, with a given wick padding
function hour(t0,a,b,pad=0.1){const out=[];for(let i=0;i<12;i++){const o=a+(b-a)*i/12,c=a+(b-a)*(i+1)/12;out.push({ts:t0+i*300,open:o,high:Math.max(o,c)+pad,low:Math.min(o,c)-pad,close:c});}return out;}
const T0=Date.UTC(2026,11,1,0)/1000;
// hours: flat 100, strong up 100->110, up 110->112 => bullish FVG between hour0 high (~100.1) and hour2 low (~109.9)
function setup(){return [...hour(T0,100,100.05),...hour(T0+3600,100,110),...hour(T0+7200,110,112)];}

test("detects an H1 bullish FVG once the third hour has closed",()=>{
  const {state}=fvgStep(null,[...setup(),...hour(T0+10800,112,112.5)].slice(0,37));
  assert.equal(state.zones.length,1);assert.equal(state.zones[0].dir,1);
  assert.ok(state.zones[0].bot<101&&state.zones[0].top>109);
});

test("pullback into the FVG then an M5 engulfing CHoCH gives one buy; stop beyond the pullback and the zone bottom",()=>{
  const c=[...setup()];let t=T0+10800;
  // drift down into the zone (lower highs), then a red candle, then a big green engulfing that breaks the last 6 highs
  const path=[111.5,111,110.5,110,109.6,109.3,109.2];let px=112;
  for(const q of path){c.push({ts:t,open:px,high:px+0.05,low:q-0.05,close:q});px=q;t+=300;}
  c.push({ts:t,open:109.2,high:109.25,low:108.9,close:109.0});t+=300;                 // red
  c.push({ts:t,open:108.95,high:111.6,low:108.95,close:111.6});t+=300;               // engulfing + CHoCH above 111.55
  const {signals,state}=fvgStep(null,c);
  assert.equal(signals.length,1);assert.equal(signals[0].side,1);
  const bot=signals[0].zone[0];
  assert.ok(Math.abs(signals[0].stop-Math.min(108.9,bot))<1e-9,"stop = min(pullback low, zone bottom), as in the study");
  assert.ok(Math.abs(signals[0].risk-(111.6-signals[0].stop))<1e-9);
  assert.equal(state.zones.length,0,"one trade per FVG");
  assert.equal(VTA_TESTS.vta_fvg_choch.targetR,2);
});

test("an H1 close below the zone kills it; split runs equal one run",()=>{
  const c=[...setup(),...hour(T0+10800,112,95),...hour(T0+14400,95,95.2)];
  assert.equal(fvgStep(null,c).state.zones.filter(z=>z.dir===1).length,0);
  const a=fvgStep(null,setup().slice(0,20)),b=fvgStep(a.state,setup()),one=fvgStep(null,setup());
  assert.deepEqual(b.state,one.state);
});
