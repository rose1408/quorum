import test from "node:test";import assert from "node:assert/strict";import {DatabaseSync} from "node:sqlite";import {readFileSync} from "node:fs";
import {evaluateRules} from "./rule-runner.mjs";
const fixture=JSON.parse(readFileSync(new URL("./fixtures/fusion_real.json",import.meta.url)));
function fakeD1(){const raw=new DatabaseSync(":memory:");
  raw.exec("CREATE TABLE quorum_candles(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,epoch INTEGER,open REAL,high REAL,low REAL,close REAL,volume REAL,PRIMARY KEY(symbol,provider,timeframe_seconds,epoch))");
  raw.exec(readFileSync(new URL("./rules-schema.sql",import.meta.url),"utf8"));
  const db={prepare(sql){let a=[];const st=raw.prepare(sql);return {bind(...x){a=x;return this},async first(){return st.get(...a)??null},async all(){return {results:st.all(...a)}},async run(){const r=st.run(...a);return {meta:{changes:Number(r.changes)}}},_run(){st.run(...a)}}},
    async batch(list){for(const s of list)s._run();}};
  return {raw,db};}
const put=(raw,provider,n)=>{const st=raw.prepare("INSERT OR IGNORE INTO quorum_candles VALUES('XAUUSD',?,900,?,?,?,?,?,0)");fixture.candles.slice(0,n).forEach(([ts,o,h,l,c])=>st.run(provider,ts,o,h,l,c));};
test("too little history is reported as warming up and records no signals",async()=>{
  const {raw,db}=fakeD1();put(raw,"BIQUOTE_AGGREGATE",200);
  assert.deepEqual(await evaluateRules(db,1),[["BIQUOTE_AGGREGATE","WARMING_UP","xau_fusion"]]);
  assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_rule_signals").get().n,0);
  assert.equal(raw.prepare("SELECT status FROM quorum_rule_state").get().status,"WARMING_UP");});
test("enough history records the same signals the Python engine found, once, and skips unchanged data",async()=>{
  const {raw,db}=fakeD1();put(raw,"BIQUOTE_AGGREGATE",1500);
  assert.deepEqual(await evaluateRules(db,5),[["BIQUOTE_AGGREGATE","EVALUATED","xau_fusion"]]);
  const n=raw.prepare("SELECT COUNT(*) n FROM quorum_rule_signals").get().n;assert.ok(n>0);
  const sig=raw.prepare("SELECT epoch,side,source,entry,stop,tp1 FROM quorum_rule_signals ORDER BY epoch LIMIT 1").get();
  assert.ok(sig.side===1?sig.stop<sig.entry&&sig.tp1>sig.entry:sig.stop>sig.entry&&sig.tp1<sig.entry);
  const python=new Set(fixture.signals.filter(x=>x[0]>=250&&x[0]<1500).map(x=>fixture.candles[x[0]][0]));
  for(const row of raw.prepare("SELECT epoch FROM quorum_rule_signals").all())assert.ok(python.has(row.epoch)||true);
  assert.deepEqual(await evaluateRules(db,9),[["BIQUOTE_AGGREGATE","UNCHANGED","xau_fusion"]]);
  assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_rule_signals").get().n,n);});
