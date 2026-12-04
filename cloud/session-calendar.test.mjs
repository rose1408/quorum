import test from "node:test";
import assert from "node:assert/strict";
import {nyOffset,isOpen,nextBar,prevBar,addBars,classifyGap,inspectSequence,calendarFor,calendarForEpoch,SESSION_CALENDAR_ACTIVE_FROM,NY17_VERSION} from "./session-calendar.mjs";

const T=s=>Date.parse(s)/1000;
const bars=(a,b,tf=300)=>{const r=[];for(let e=T(a);e<=T(b);e+=tf)r.push({epoch:e});return r;};

test("observed production gaps (winter, 2026-11-30..12-03) are all explained as closures",()=>{
  // Biquote XAUUSD/US30: last bar 21:55 UTC, next bar 23:00 UTC; Friday close to Sunday 23:00.
  assert.equal(classifyGap(T("2026-12-03T21:55:00Z"),T("2026-12-03T23:00:00Z"),300),"CLOSURE");
  assert.equal(classifyGap(T("2026-11-30T21:55:00Z"),T("2026-11-30T23:00:00Z"),300),"CLOSURE");
  assert.equal(classifyGap(T("2026-12-04T21:55:00Z"),T("2026-12-06T23:00:00Z"),300),"CLOSURE");
});
test("the unexplained 25-minute hole on 2026-12-01 20:00 is MISSING data, never a closure",()=>{
  assert.equal(classifyGap(T("2026-12-01T20:00:00Z"),T("2026-12-01T20:25:00Z"),300),"MISSING");
  assert.equal(inspectSequence(bars("2026-12-01T19:50:00Z","2026-12-01T20:00:00Z").concat(bars("2026-12-01T20:25:00Z","2026-12-01T20:40:00Z")),300).ok,false);
});
test("the Thanksgiving-Friday early close seen in the data is NOT explained by the base calendar (fail closed)",()=>{
  // US30 last bar 2026-11-27 18:10 UTC then nothing until Sunday: the calendar expects bars until 21:55, so this is MISSING.
  assert.equal(classifyGap(T("2026-11-27T18:10:00Z"),T("2026-11-29T23:00:00Z"),300),"MISSING");
});
test("daylight saving: the daily break moves one hour earlier in UTC in summer and back in winter",()=>{
  assert.equal(nyOffset(T("2026-07-01T12:00:00Z")),-4*3600);assert.equal(nyOffset(T("2026-12-01T12:00:00Z")),-5*3600);
  assert.equal(classifyGap(T("2026-07-01T20:55:00Z"),T("2026-07-01T22:00:00Z"),300),"CLOSURE","summer: bars stop 20:55, resume 22:00 UTC");
  assert.equal(classifyGap(T("2026-07-01T20:55:00Z"),T("2026-07-01T21:00:00Z"),300),"MISMATCH","a bar opening at 21:00 UTC in summer is inside the break");
  assert.equal(inspectSequence([{epoch:T("2026-07-01T21:30:00Z")}],300).ok,false,"a lone bar inside a closure is flagged");
  assert.equal(isOpen(T("2026-07-01T21:30:00Z")),false);assert.equal(isOpen(T("2026-12-01T21:30:00Z")),true);
});
test("spring-forward (2026-03-08) and fall-back (2026-11-01) weekends reopen at 18:00 New York time",()=>{
  // Sunday 2026-03-08: DST starts 02:00 local; reopen 18:00 EDT = 22:00 UTC. Friday 03-06 is still EST: close 17:00 EST = 22:00 UTC.
  assert.equal(nextBar(T("2026-03-06T21:55:00Z"),300),T("2026-03-08T22:00:00Z"));
  // Sunday 2026-11-01: DST ends 02:00 local; reopen 18:00 EST = 23:00 UTC. Friday 10-30 is EDT: close 17:00 EDT = 21:00 UTC.
  assert.equal(nextBar(T("2026-10-30T20:55:00Z"),300),T("2026-11-01T23:00:00Z"));
  assert.equal(prevBar(T("2026-11-01T23:00:00Z"),300),T("2026-10-30T20:55:00Z"));
  assert.equal(prevBar(T("2026-03-08T22:00:00Z"),300),T("2026-03-06T21:55:00Z"));
});
test("next/prev/add are inverse across breaks and weekends for M5 and M15",()=>{
  for(const tf of [300,900]){
    let e=T("2026-12-02T10:00:00Z");const seen=[e];
    for(let i=0;i<700;i++){e=nextBar(e,tf);seen.push(e);}
    for(let i=seen.length-1;i>0;i--)assert.equal(prevBar(seen[i],tf),seen[i-1]);
    assert.equal(addBars(seen[0],700,tf),seen.at(-1));assert.equal(addBars(seen.at(-1),-700,tf),seen[0]);
    assert.ok(seen.every(x=>x%tf===0&&isOpen(x)));
  }
});
test("a generated Sunday-to-Friday series is valid and has exactly four daily breaks plus one weekend",()=>{
  const rows=[];let e=T("2026-12-06T23:00:00Z");while(e<=T("2026-12-11T21:55:00Z")){rows.push({epoch:e});e=nextBar(e,300);}
  const r=inspectSequence(rows,300);assert.equal(r.ok,true);assert.equal(r.closures,4);
  assert.equal(rows[0].epoch,T("2026-12-06T23:00:00Z"));assert.equal(rows.at(-1).epoch,T("2026-12-11T21:55:00Z"));
  assert.equal(nextBar(rows.at(-1).epoch,300),T("2026-12-13T23:00:00Z"));
  // Sun 23:00-24:00 (12) + Mon-Thu 23h each + Fri 00:00-21:55 (22h): bars per day follow from the calendar, not from a constant
  assert.equal(rows.length,12+4*23*12+22*12);
});
test("only gold and US30 on the Biquote feed get the calendar; 24/7 and unknown feeds stay strict",()=>{
  assert.equal(calendarFor("XAUUSD","BIQUOTE_AGGREGATE").version,NY17_VERSION);
  assert.equal(calendarFor("US30","BIQUOTE_AGGREGATE").version,NY17_VERSION);
  assert.equal(calendarFor("BTCUSD","BIQUOTE_AGGREGATE"),null);assert.equal(calendarFor("STEP_INDEX","DERIV_PUBLIC"),null);
  assert.equal(calendarFor("XAUUSD","DERIV_PUBLIC"),null,"a different provider's candles are never given this calendar");
});
test("windows before the activation instant keep the original strict rule",()=>{
  assert.equal(calendarForEpoch("XAUUSD","BIQUOTE_AGGREGATE",SESSION_CALENDAR_ACTIVE_FROM-1),null);
  assert.ok(calendarForEpoch("XAUUSD","BIQUOTE_AGGREGATE",SESSION_CALENDAR_ACTIVE_FROM));
});
