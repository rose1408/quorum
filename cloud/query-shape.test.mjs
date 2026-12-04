import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync,readdirSync} from "node:fs";

// D1 bills rows READ. SQLite only answers MIN/MAX from one index row when a single such aggregate is in the SELECT; MIN and MAX
// together (or COUNT(*)) scan the whole symbol/provider/timeframe range. Production check on 2026-12-04: the combined form read
// 1,265 rows for US30 M5, the scalar-subquery form read 2. These guards keep hot paths on the cheap forms.
const files=readdirSync(new URL("./",import.meta.url)).filter(f=>f.endsWith(".mjs")&&!f.endsWith(".test.mjs")&&f!=="build-single.mjs");
const sources=files.map(f=>[f,readFileSync(new URL("./"+f,import.meta.url),"utf8")]);

test("no live code counts candles with COUNT(*) over quorum_candles",()=>{
  for(const [f,src] of sources)assert.equal(/COUNT\(\*\)[^"`;]*FROM quorum_candles/i.test(src),false,f+" counts candles with COUNT(*)");
});

test("MIN(epoch) and MAX(epoch) are never combined in one candle SELECT (use scalar subqueries)",()=>{
  for(const [f,src] of sources)for(const m of src.matchAll(/SELECT([^"`;]*?)FROM quorum_candles/gi)){
    const cols=m[1];
    if(/MIN\(epoch\)/i.test(cols)&&/MAX\(epoch\)/i.test(cols)){
      // allowed only when each aggregate sits in its own parenthesised subquery, which the regexp above does not span
      assert.fail(f+": combined MIN/MAX scan: "+m[0].slice(0,120));
    }
  }
});

test("the rule runner never scans for providers when a rule declares its sources",()=>{
  const src=readFileSync(new URL("./rule-runner.mjs",import.meta.url),"utf8");
  assert.match(src,/if\(r\.sources\)\{providers=r\.sources\.map/);
});
