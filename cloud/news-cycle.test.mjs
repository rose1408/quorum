import test from "node:test";
import assert from "node:assert/strict";
import {newsCycle} from "./worker.mjs";

const slot=900*1000000; // exactly on a 15-minute boundary
const db=(gh,own=null)=>({prepare:sql=>({first:async()=>sql.includes("worker-news-collector")?own:gh,bind:()=>({all:async()=>({results:[]})})})});
const runner=calls=>async o=>{calls.push(o);return {status:"ONLINE"};};

test("only one slot in every fifteen minutes is due",async()=>{
  const calls=[];
  assert.equal(await newsCycle(db(null),slot+300,runner(calls)),"NOT_DUE");
  assert.equal(calls.length,0);
});
test("stays quiet while the GitHub news collector is healthy, takes over when it goes stale",async()=>{
  const calls=[];
  assert.equal(await newsCycle(db({status:"ONLINE",heartbeat_at:slot-600}),slot+5,runner(calls)),"GITHUB_NEWS_FRESH");
  assert.equal(calls.length,0);
  assert.equal(await newsCycle(db({status:"ONLINE",heartbeat_at:slot-3600}),slot+5,runner(calls)),"ONLINE");
  assert.equal(calls[0].workerId,"worker-news-collector");
  assert.equal(await newsCycle(db({status:"FAILED_HTTP_429",heartbeat_at:slot-60}),slot+5,runner(calls)),"ONLINE");
});
test("backs off for an hour after the fallback itself was rate limited, then recovers",async()=>{
  const calls=[];
  const stale={status:"ONLINE",heartbeat_at:slot-3600};
  assert.equal(await newsCycle(db(stale,{status:"FAILED_HTTP_429",heartbeat_at:slot-900}),slot+5,runner(calls)),"RATE_LIMIT_BACKOFF");
  assert.equal(calls.length,0);
  assert.equal(await newsCycle(db(stale,{status:"FAILED_HTTP_429",heartbeat_at:slot-3700}),slot+5,runner(calls)),"ONLINE");
  assert.equal(calls.length,1);
});
