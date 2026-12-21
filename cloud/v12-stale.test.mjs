import test from "node:test";
import assert from "node:assert/strict";
import {v12Stale} from "./worker.mjs";
import {calendarFor} from "./session-calendar.mjs";

const U=(y,m,d,h,mi=0)=>Date.UTC(y,m-1,d,h,mi)/1000;
const gold=calendarFor("XAUUSD","BIQUOTE_AGGREGATE");
const lastFri=U(2026,12,18,21,55);   // last bar before the Friday close

test("a weekend closure is not stale on a calendar feed",()=>{
  assert.ok(gold,"gold has an evidence-backed calendar");
  assert.equal(v12Stale(gold,lastFri,U(2026,12,20,7,24),300),false);
  assert.equal(v12Stale(gold,lastFri,U(2026,12,20,23,10),300),false);   // 10 min after the Sunday reopen: inside the 15-minute grace
});
test("missing bars after the reopen are stale",()=>{
  assert.equal(v12Stale(gold,lastFri,U(2026,12,21,3,0),300),true);
});
test("mid-week silence is stale",()=>{
  assert.equal(v12Stale(gold,U(2026,12,16,10,0),U(2026,12,16,15,0),300),true);
});
test("without a calendar the strict rule is kept",()=>{
  assert.equal(v12Stale(null,lastFri,U(2026,12,20,7,24),300),true);
  assert.equal(v12Stale(undefined,U(2026,12,16,10,0),U(2026,12,16,10,10),300),false);
});

// Boundary cases: M5 and M15, gold and US30, daily break, weekend reopen, missing final-session bars, DST in both directions.
const FEEDS=[["XAUUSD",300],["XAUUSD",900],["US30",300]];
const grace=tf=>Math.max(900,3*tf);
const cal=sym=>calendarFor(sym,"BIQUOTE_AGGREGATE");
const lastBar=(close,tf)=>close-tf;

test("weekend reopen: not stale inside the grace, stale just after it (winter)",()=>{
  const close=U(2026,12,18,22,0);
  for(const [sym,tf] of FEEDS){
    const c=cal(sym),last=lastBar(close,tf),reopen=U(2026,12,20,23,0);
    assert.equal(v12Stale(c,last,U(2026,12,20,22,55),tf),false,`${sym} ${tf} closed`);
    assert.equal(v12Stale(c,last,reopen+grace(tf),tf),false,`${sym} ${tf} at the edge of the grace`);
    assert.equal(v12Stale(c,last,reopen+grace(tf)+1,tf),true,`${sym} ${tf} just past the grace`);
  }
});
test("daily break 17:00-18:00 New York",()=>{
  for(const [sym,tf] of FEEDS){
    const c=cal(sym),last=lastBar(U(2026,12,16,22,0),tf),reopen=U(2026,12,16,23,0);
    assert.equal(v12Stale(c,last,U(2026,12,16,22,30),tf),false);
    assert.equal(v12Stale(c,last,reopen+grace(tf),tf),false);
    assert.equal(v12Stale(c,last,reopen+grace(tf)+1,tf),true);
  }
});
test("missing final-session bars are a real stall even while the market is closed",()=>{
  for(const [sym,tf] of FEEDS){
    const c=cal(sym),last=U(2026,12,18,22,0)-3*tf;      // the last two bars before the close never arrived
    assert.equal(v12Stale(c,last,U(2026,12,19,12,0),tf),true);
  }
});
test("DST autumn: Friday close 21:00 UTC, Sunday reopen 23:00 UTC",()=>{
  for(const [sym,tf] of FEEDS){
    const c=cal(sym),last=lastBar(U(2026,10,30,21,0),tf),reopen=U(2026,11,1,23,0);
    assert.equal(v12Stale(c,last,U(2026,11,1,22,50),tf),false);
    assert.equal(v12Stale(c,last,reopen+grace(tf),tf),false);
    assert.equal(v12Stale(c,last,reopen+grace(tf)+1,tf),true);
  }
});
test("DST spring: Friday close 22:00 UTC, Sunday reopen 22:00 UTC",()=>{
  for(const [sym,tf] of FEEDS){
    const c=cal(sym),last=lastBar(U(2026,3,6,22,0),tf),reopen=U(2026,3,8,22,0);
    assert.equal(v12Stale(c,last,U(2026,3,8,21,55),tf),false);
    assert.equal(v12Stale(c,last,reopen+grace(tf),tf),false);
    assert.equal(v12Stale(c,last,reopen+grace(tf)+1,tf),true);
  }
});
test("feeds without a calendar keep the strict rule at the boundary",()=>{
  assert.equal(v12Stale(null,1000,1000+300+900,300),false);
  assert.equal(v12Stale(null,1000,1000+300+901,300),true);
});
