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
