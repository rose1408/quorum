import test from "node:test";import assert from "node:assert/strict";import {DatabaseSync} from "node:sqlite";import {readFileSync} from "node:fs";
import {meteredDb,flushQueryProfile,sqlSignature} from "./worker.mjs";
import {evaluateRules,RULES} from "./rule-runner.mjs";

// A D1 stand-in that reports rows_read like D1 does: rows scanned, approximated by the rows the statement returned.
function fake(){const raw=new DatabaseSync(":memory:");raw.exec(readFileSync(new URL("./lab-schema.sql",import.meta.url),"utf8").split("\n").filter(l=>!l.startsWith("--")).join("\n"));
  raw.exec("CREATE TABLE t(a INTEGER)");raw.exec("INSERT INTO t VALUES (1),(2),(3)");
  const prep=sql=>{const st=raw.prepare(sql);let a=[];const o={bind(...x){a=x;return o},async all(){const r=st.all(...a);return {results:r,meta:{rows_read:r.length,rows_written:0}}},async run(){st.run(...a);return {meta:{rows_read:0,rows_written:1}}},_all:()=>st.all(...a)};return o;};
  return {raw,db:{prepare:prep,async batch(l){return l.map(s=>{s._all();return {meta:{rows_read:0,rows_written:1}};});}}};}

test("meteredDb attributes rows read to normalised statements and flushes the heaviest ones",async()=>{
  const {raw,db}=fake(),tally={reads:0,writes:0},m=meteredDb(db,tally);
  await flushQueryProfile(db,1_000_000,true); // drain anything left by other tests
  for(let i=0;i<3;i++)await m.prepare("SELECT   a FROM t\n WHERE a>?").bind(0).all();
  await m.prepare("SELECT a FROM t WHERE a=?").bind(2).first();
  assert.equal(tally.reads,10);
  assert.equal(await flushQueryProfile(db,1_000_000+5),0,"inside the flush interval nothing is written");
  assert.equal(await flushQueryProfile(db,1_000_000+700),2);
  const rows=raw.prepare("SELECT sig,calls,rows_read FROM quorum_query_profile ORDER BY rows_read DESC").all();
  assert.deepEqual(rows.map(r=>[r.sig,r.calls,r.rows_read]),[["SELECT a FROM t WHERE a>?",3,9],["SELECT a FROM t WHERE a=?",1,1]]);
  assert.equal(sqlSignature("a \n  b"),"a b");});

test("flushing the profile with the table missing never throws",async()=>{
  const raw=new DatabaseSync(":memory:"),db={prepare:s=>{const st=raw.prepare(s);return {bind(){return this},_all:()=>st.all()};},async batch(l){l.forEach(s=>s._all());return [];}};
  const {db:good}=fake(),m=meteredDb(good,{reads:0,writes:0});await m.prepare("SELECT a FROM t").all();
  assert.equal(await flushQueryProfile(db,2_000_000,true),0);});

test("every rule names its sources, so a scheduled run never scans stored candles to discover providers",async()=>{
  for(const r of RULES)assert.ok(Array.isArray(r.sources)&&r.sources.length,r.rule+" must name its sources");
  const seen=[];const raw=new DatabaseSync(":memory:");
  raw.exec("CREATE TABLE quorum_candles(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,epoch INTEGER,open REAL,high REAL,low REAL,close REAL,volume REAL,PRIMARY KEY(symbol,provider,timeframe_seconds,epoch))");
  raw.exec(readFileSync(new URL("./rules-schema.sql",import.meta.url),"utf8"));
  const db={prepare(sql){seen.push(sql);const st=raw.prepare(sql);let a=[];return {bind(...x){a=x;return this},async first(){return st.get(...a)??null},async all(){return {results:st.all(...a)}},async run(){st.run(...a);return {}}};},async batch(){}};
  await evaluateRules(db,1);
  assert.equal(seen.filter(s=>/DISTINCT\s+provider/i.test(s)).length,0);});

import {sqlCategory,flushReadCategories,CATEGORY_TOP} from "./worker.mjs";
test("read categories hold operation, table and shape only, never parameters or contents",()=>{
  assert.equal(sqlCategory("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY epoch DESC LIMIT ?"),"select:quorum_candles:newest_window");
  assert.equal(sqlCategory("SELECT MAX(epoch) AS e FROM quorum_candles WHERE symbol=?"),"select:quorum_candles:latest_epoch");
  assert.equal(sqlCategory("SELECT x FROM quorum_candles WHERE epoch>=? AND epoch<=?"),"select:quorum_candles:range");
  assert.equal(sqlCategory("INSERT INTO quorum_rule_signals(a) VALUES (?)"),"insert:quorum_rule_signals");
  assert.ok(!/BTC|XAU|\d{5}/.test(sqlCategory("SELECT a FROM t WHERE s='XAUUSD' AND e=1797000000")));
});
test("category counters are bounded, flushed rarely, tagged by source, and never throw",async()=>{
  const {raw,db}=fake(),tally={reads:0,writes:0},m=meteredDb(db,tally,"scheduled");
  await flushReadCategories(db,5_000_000,true);
  for(let i=0;i<30;i++)await m.prepare("SELECT a FROM t WHERE a>?").bind(0).all();
  assert.equal(await flushReadCategories(db,5_000_010),0,"inside the hourly interval nothing is written");
  const n=await flushReadCategories(db,5_000_000+4000);assert.ok(n>=1&&n<=CATEGORY_TOP);
  const row=raw.prepare("SELECT sig,calls,rows_read FROM quorum_query_profile WHERE sig LIKE 'CAT|scheduled|%'").get();
  assert.equal(row.sig,"CAT|scheduled|select:t");assert.equal(row.calls,30);
  const bad={prepare(){throw new Error("no table")},batch(){throw new Error("no table")}};
  await m.prepare("SELECT a FROM t").all();assert.equal(await flushReadCategories(bad,9_000_000,true),0);
});

test("HTTP requests flush their own category counters, hourly and bounded", async () => {
  const mod = await import("./worker.mjs");
  const rows = [];
  const raw = {
    prepare(sql){ const st={bound:null,bind(...a){st.bound=a;return st;},run:async()=>({meta:{rows_read:0}}),all:async()=>({results:[],meta:{rows_read:3}}),first:async()=>null}; st.sql=sql; return st; },
    async batch(list){ for(const st of list) rows.push(st.bound); return []; },
  };
  const t={reads:0,writes:0};
  const db=mod.meteredDb(raw,t,"http");
  await db.prepare("SELECT epoch FROM quorum_candles WHERE symbol=? ORDER BY epoch DESC LIMIT ?").bind("SECRET_SYMBOL",5).all();
  const now=Math.floor(Date.now()/1000)+7200;
  await mod.noteHttpUsage(raw,t,now);
  const http=rows.filter(r=>String(r[1]).startsWith("CAT|http|"));
  assert.ok(http.length>=1 && http.length<=mod.CATEGORY_TOP);
  assert.ok(!JSON.stringify(rows).includes("SECRET_SYMBOL"));
  const before=rows.length;
  await mod.noteHttpUsage(raw,t,now+60);
  assert.equal(rows.length,before);
});
