import test from "node:test";
import assert from "node:assert/strict";
import {feedWatchdog,marketClosed} from "./worker.mjs";

const slot=Math.floor(Date.UTC(2026,11,2,10,0,0)/1000); // Wednesday 10:00 UTC, on a 5-minute boundary
function fakeDb(last,recent=false){
  const inserted=[];
  return {inserted,prepare:sql=>({bind:(...p)=>({
    first:async()=>sql.includes("MAX(epoch)")?{last:typeof last==="function"?last(p):last}:recent?{x:1}:null,
    run:async()=>{inserted.push([sql,p]);return {};}})})};
}
test("quiet when feeds are fresh, loud when one is stale, and not repeated within 30 minutes",async()=>{
  assert.equal(await feedWatchdog(fakeDb(slot-300),slot+5),0);
  const stale=fakeDb(slot-7200);
  assert.equal(await feedWatchdog(stale,slot+5),5);
  assert.match(stale.inserted[0][1][1],/minutes old/);
  assert.equal(await feedWatchdog(fakeDb(slot-7200,true),slot+5),0);
});
test("only runs once per five minutes and never alarms while the market is closed",async()=>{
  assert.equal(await feedWatchdog(fakeDb(slot-7200),slot+120),0);
  const sat=Math.floor(Date.UTC(2026,11,5,10,0,0)/1000);
  assert.equal(marketClosed("session",sat),true);
  assert.equal(marketClosed("24/7",sat),false);
  assert.equal(marketClosed("session",slot),false);
  assert.equal(await feedWatchdog(fakeDb(sat-90000),sat+5),2,"only the 24/7 feeds (Step Index and BTCUSD) are judged on a Saturday");
});

test("the first minutes after the daily break do not raise a stale alarm",()=>{
  assert.equal(marketClosed("session",Date.UTC(2026,11,2,23,0,31)/1000),true);
  assert.equal(marketClosed("session",Date.UTC(2026,11,2,23,30,0)/1000),false);
});
