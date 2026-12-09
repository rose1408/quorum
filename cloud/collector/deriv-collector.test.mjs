import test from "node:test";
import assert from "node:assert/strict";
import {run,d1Client,loop,backoffSeconds,isRateLimited} from "./deriv-collector.mjs";

const now=1796300000-(1796300000%300)+60; // just after a bar boundary
const bar=e=>({epoch:e,open:100,high:101,low:99,close:100.5});
function payload(epochs){return {msg_type:"candles",req_id:1,echo_req:{ticks_history:"stpRNG",granularity:300},candles:epochs.map(bar)};}
function fakeDb(known=[],collector=null){
  const calls=[];
  const query=async(sql,params=[])=>{calls.push([sql,params]);
    if(sql.startsWith("SELECT epoch"))return known;
    if(sql.startsWith("SELECT last_candle_epoch"))return collector?[collector]:[];
    return [];};
  return {query,calls};
}
const grid=n=>Array.from({length:n},(_,i)=>now-60-300*(n-i)+300-300);

test("stores only the missing closed bars and records a healthy collector",async()=>{
  const open=Math.floor(now/300)*300;               // the forming bar's open time
  const epochs=[open-1200,open-900,open-600,open-300,open]; // last one is still forming
  const db=fakeDb([{epoch:open-1200,open:100,high:101,low:99,close:100.5}]);
  const r=await run({query:db.query,now,request:async()=>payload(epochs)});
  assert.equal(r.ok,true);
  const inserts=db.calls.filter(c=>c[0].startsWith("INSERT OR IGNORE"));
  const stored=inserts.flatMap(c=>c[1].filter((v,i)=>i%9===3));
  assert.ok(!stored.includes(open),"the forming bar must not be stored");
  assert.ok(!stored.includes(open-1200),"an already stored bar must not be inserted again");
  assert.deepEqual(stored.sort(),[open-900,open-600,open-300]);
  assert.ok(db.calls.some(c=>c[0].includes("quorum_collectors")&&c[1].includes(0)||c[0].includes("failure_count=0")));
  assert.ok(db.calls.some(c=>c[0].includes("quorum_workers")&&c[1][2]==="ONLINE"));
});

test("a Deriv failure is recorded as a heartbeat and writes no candles",async()=>{
  const db=fakeDb();
  const r=await run({query:db.query,now,request:async()=>{throw Error("DERIV_UPGRADE_HTTP_429")}});
  assert.equal(r.ok,false);
  assert.equal(db.calls.filter(c=>c[0].includes("quorum_candles")).length,0);
  assert.equal(db.calls[0][1][2],"FAILED_DERIV_UPGRADE_HTTP_429");
});

test("a changed historical bar is reported, never overwritten",async()=>{
  const open=Math.floor(now/300)*300;
  const db=fakeDb([{epoch:open-300,open:1,high:2,low:0.5,close:1.5}]);
  const r=await run({query:db.query,now,request:async()=>payload([open-300,open])});
  assert.equal(r.conflicts,1);
  assert.ok(db.calls.some(c=>c[0].includes("CANDLE_REVISION_CONFLICT")));
  assert.equal(db.calls.filter(c=>c[0].startsWith("INSERT OR IGNORE")).length,0);
});

test("the D1 client fails closed on an API error and never echoes the token",async()=>{
  const q=d1Client({accountId:"a",databaseId:"d",token:"SECRET"},async()=>({ok:false,status:403,json:async()=>({success:false})}));
  await assert.rejects(q("SELECT 1"),e=>e.message==="D1_HTTP_403"&&!e.message.includes("SECRET"));
});

test("the loop collects each bar once, runs news every third pass, and stops before the deadline",async()=>{
  let clock=now;const slept=[],logs=[],newsCalls=[];
  const open=()=>Math.floor(clock/300)*300;
  const db=fakeDb();
  const n=await loop({query:db.query,minutes:25,now:()=>clock,sleep:async ms=>{slept.push(ms);clock+=ms/1000;},
    request:async()=>payload([open()-600,open()-300,open()]),newsRun:async()=>{newsCalls.push(clock);return {ok:true};},log:l=>logs.push(l)});
  assert.ok(n>=3&&n<=5,"iterations "+n);
  assert.equal(newsCalls.length,Math.ceil(n/3));
  assert.ok(slept.every(ms=>ms>0&&ms<=325000),"sleeps align to bar boundaries");
  assert.ok(clock<=now+25*60);
});

test("a thrown error inside the loop is logged and the loop carries on",async()=>{
  let clock=now,calls=0;
  const n=await loop({query:async()=>[],minutes:12,now:()=>clock,sleep:async ms=>{clock+=ms/1000;},
    request:async()=>{calls++;throw Error("DERIV_RESPONSE_TIMEOUT")},log:()=>{}});   // not a rate limit: normal cadence (rate limits back off, see below)
  assert.ok(n>=2&&calls===n);
});

test("rate-limit failures back off exponentially (bounded) and a success resets the wait",async()=>{
  assert.deepEqual([0,1,2,3,4,5,9].map(backoffSeconds),[0,300,600,1200,2400,3600,3600]);
  assert.ok(isRateLimited("DERIV_UPGRADE_HTTP_429")&&isRateLimited("RateLimit")&&!isRateLimited("DERIV_CONNECT_TIMEOUT")&&!isRateLimited("D1_HTTP_4290"));
  let clock=now,calls=0;const stamps=[];
  await loop({query:async()=>[],minutes:300,now:()=>clock,sleep:async ms=>{clock+=ms/1000;},
    request:async()=>{calls++;stamps.push(clock);throw Error("DERIV_UPGRADE_HTTP_429")},log:()=>{}});
  const gaps=stamps.slice(1).map((t,i)=>t-stamps[i]);
  assert.ok(gaps[0]>=300&&gaps[1]>=gaps[0]&&gaps[2]>gaps[1],"gaps widen "+gaps);
  assert.ok(gaps.every(g=>g<=3600+330),"bounded");
  assert.ok(calls<20,"far fewer than one per 5 minutes: "+calls);
});

test("non-rate-limit failures keep the normal cadence",async()=>{
  let clock=now,calls=0;
  await loop({query:async()=>[],minutes:30,now:()=>clock,sleep:async ms=>{clock+=ms/1000;},
    request:async()=>{calls++;throw Error("DERIV_CONNECT_TIMEOUT")},log:()=>{}});
  assert.ok(calls>=5,"calls "+calls);
});
