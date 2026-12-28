// Regression guard for the 2026-12-23 incident (a US30 stretch-fade self-join read 48.6 million rows in one run).
// Static checks over the Worker's SQL so a costly query shape cannot return unnoticed. They complement, not replace, review.
import test from "node:test";import assert from "node:assert/strict";import {readFileSync,readdirSync} from "node:fs";
const files=readdirSync(new URL(".",import.meta.url)).filter(f=>/^(vta|vta-runner|worker|app|lab|home)\.mjs$/.test(f));
const src=Object.fromEntries(files.map(f=>[f,readFileSync(new URL("./"+f,import.meta.url),"utf8")]));
const sqlStrings=s=>[...s.matchAll(/(["'`])((?:SELECT|INSERT|UPDATE|DELETE)\b(?:\\.|(?!\1)[^\\])*)\1/gs)].map(m=>m[2]);

test("no SQL joins quorum_candles to itself",()=>{
  for(const [f,s] of Object.entries(src))for(const q of sqlStrings(s)){
    // correlated subqueries that seek the primary key are fine; a JOIN against the candle table from a query that also reads it is the incident shape
    if(/\bJOIN\s+quorum_candles\b/i.test(q)&&/\bFROM\s+quorum_candles\b/i.test(q))assert.fail(f+": self-join on quorum_candles: "+q.slice(0,120));
  }
});
test("paper-test candle reads are bounded (LIMIT, an epoch range or a MAX/primary-key lookup)",()=>{
  const q=sqlStrings(src["vta-runner.mjs"]).filter(x=>/FROM quorum_candles/i.test(x));
  assert.ok(q.length>0);
  for(const x of q)assert.ok(/LIMIT|MAX\(epoch\)|epoch\s*=\s*\?|epoch>=\?\s*AND\s*epoch<\?/i.test(x)||/\$\{sql\}/.test(x),"unbounded candle read: "+x.slice(0,140));
});
test("the stretch-fade day read stays a two-lookup primary-key query",()=>{
  const m=src["vta-runner.mjs"].match(/const DAY_SQL="([^"]+)"/);assert.ok(m);
  assert.equal((m[1].match(/ORDER BY epoch(?: DESC)? LIMIT 1/g)||[]).length,2);
  assert.ok(!/JOIN/i.test(m[1]));
});
test("the dashboard summary reads no candle table",()=>{
  const body=src["vta-runner.mjs"].slice(src["vta-runner.mjs"].indexOf("export async function vtaSummary"));
  assert.ok(!/quorum_candles/.test(body));
});
