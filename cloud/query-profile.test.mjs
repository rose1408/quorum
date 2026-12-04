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
