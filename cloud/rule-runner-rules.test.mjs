import test from "node:test";import assert from "node:assert/strict";import {DatabaseSync} from "node:sqlite";import {readFileSync} from "node:fs";
import {evaluateRules,RULES} from "./rule-runner.mjs";
const fx=n=>JSON.parse(readFileSync(new URL("./fixtures/"+n,import.meta.url)));
function fakeD1(){const raw=new DatabaseSync(":memory:");
  raw.exec("CREATE TABLE quorum_candles(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,epoch INTEGER,open REAL,high REAL,low REAL,close REAL,volume REAL,PRIMARY KEY(symbol,provider,timeframe_seconds,epoch))");
  raw.exec(readFileSync(new URL("./rules-schema.sql",import.meta.url),"utf8"));
  const db={prepare(sql){let a=[];const st=raw.prepare(sql);return {bind(...x){a=x;return this},async first(){return st.get(...a)??null},async all(){return {results:st.all(...a)}},async run(){const r=st.run(...a);return {meta:{changes:Number(r.changes)}}},_run(){st.run(...a)}}},
    async batch(list){for(const s of list)s._run();}};
  return {raw,db};}
const put=(raw,symbol,tf,candles)=>{const st=raw.prepare("INSERT OR IGNORE INTO quorum_candles VALUES(?,?,?,?,?,?,?,?,0)");const feed=symbol==="US30"||symbol==="XAUUSD"?"BIQUOTE_AGGREGATE":symbol==="STEP_INDEX"?"DERIV_PUBLIC":"TEST_FEED";candles.forEach(([ts,o,h,l,c])=>st.run(symbol,feed,tf,ts,o,h,l,c));};
const signals=(raw,rule)=>raw.prepare("SELECT epoch,side,entry,stop,tp1,exit_epoch FROM quorum_rule_signals WHERE rule=? ORDER BY epoch").all(rule);
const only=name=>RULES.filter(r=>r.rule===name);

test("Step Q through the runner records exactly the signals the Python engine found",async()=>{
  const j=fx("stepq_real.json"),{raw,db}=fakeD1();put(raw,"STEP_INDEX",300,j.candles.slice(0,1500));
  assert.deepEqual(await evaluateRules(db,10,only("step_q")),[["DERIV_PUBLIC","EVALUATED","step_q"]]);
  const want=j.signals.filter(x=>x[0]>=250&&x[0]<1500).map(x=>j.candles[x[0]][0]);
  assert.ok(want.length>5);assert.deepEqual(signals(raw,"step_q").map(r=>r.epoch),want);
  for(const r of signals(raw,"step_q"))assert.ok(r.side>0?r.stop<r.entry&&r.tp1>r.entry:r.stop>r.entry&&r.tp1<r.entry);
  assert.deepEqual(await evaluateRules(db,20,only("step_q")),[["DERIV_PUBLIC","UNCHANGED","step_q"]]);});

test("the weekly dip records every Python signal, with Wednesday exits, and waits for 25 days of history",async()=>{
  const j=fx("weekly_dip_real.json"),{raw,db}=fakeD1();
  put(raw,"US30",300,j.candles.slice(0,1000));
  const mondayNow=j.candles[j.signals[0][0]][0]+900+60;       // a minute after the 15-minute signal candle closed: inside the window by construction
  assert.deepEqual(await evaluateRules(db,mondayNow,only("us30_weekly_dip")),[["BIQUOTE_AGGREGATE","WARMING_UP","us30_weekly_dip"]]);
  assert.equal(signals(raw,"us30_weekly_dip").length,0);
  put(raw,"US30",300,j.candles);
  assert.deepEqual(await evaluateRules(db,mondayNow,only("us30_weekly_dip")),[["BIQUOTE_AGGREGATE","EVALUATED","us30_weekly_dip"]]);
  const rows=signals(raw,"us30_weekly_dip");
  assert.deepEqual(rows.map(r=>r.epoch),j.signals.map(x=>j.candles[x[0]][0]));
  j.plans.forEach((p,i)=>{assert.equal(rows[i].exit_epoch,p[3]);assert.ok(Math.abs(rows[i].stop-p[2])<1e-6);assert.equal(rows[i].tp1,0);});});

test("the weekly dip sleeps outside its window, and says so once instead of every minute",async()=>{
  const j=fx("weekly_dip_real.json"),{raw,db}=fakeD1();put(raw,"US30",300,j.candles);
  const wednesday=j.plans[0][3]-3600;
  assert.deepEqual(await evaluateRules(db,wednesday,only("us30_weekly_dip")),[["BIQUOTE_AGGREGATE","OUT_OF_WINDOW","us30_weekly_dip"]]);
  assert.deepEqual(await evaluateRules(db,wednesday+60,only("us30_weekly_dip")),[["BIQUOTE_AGGREGATE","UNCHANGED","us30_weekly_dip"]]);
  assert.equal(signals(raw,"us30_weekly_dip").length,0);});

test("all-day-long records the morning entry and sleeps the rest of the day",async()=>{
  const j=fx("all_day_long_real.json"),{raw,db}=fakeD1(),k=j.signals[3][0];
  put(raw,"US30",300,j.candles.slice(k-30,k+4));
  const morning=j.candles[k][0]+5*60+60;                       // a minute after the entry candle closed, 07:06 Philippine time
  assert.deepEqual(await evaluateRules(db,morning,only("us30_all_day_long")),[["BIQUOTE_AGGREGATE","EVALUATED","us30_all_day_long"]]);
  const rows=signals(raw,"us30_all_day_long");assert.equal(rows.length,1);assert.equal(rows[0].epoch,j.candles[k][0]);
  assert.equal(rows[0].exit_epoch,j.plans[3][3]);
  const afternoon=morning+9*3600;
  assert.deepEqual(await evaluateRules(db,afternoon,only("us30_all_day_long")),[["BIQUOTE_AGGREGATE","OUT_OF_WINDOW","us30_all_day_long"]]);
  assert.equal(raw.prepare("SELECT last_signal_epoch FROM quorum_rule_state WHERE rule='us30_all_day_long'").get().last_signal_epoch,j.candles[k][0],"last signal survives the sleep");});

test("one broken rule cannot stop the others",async()=>{
  const j=fx("stepq_real.json"),{raw,db}=fakeD1();put(raw,"STEP_INDEX",300,j.candles.slice(0,1500));
  const rules=[{...only("step_q")[0],rule:"broken",run:()=>{throw new Error("boom");}},only("step_q")[0]];
  const out=await evaluateRules(db,5,rules);
  assert.deepEqual(out,[["DERIV_PUBLIC","ERROR","broken"],["DERIV_PUBLIC","EVALUATED","step_q"]]);});

test("US30 rules ignore the retired Deriv US30 feed",async()=>{
  const j=fx("weekly_dip_real.json"),{raw,db}=fakeD1();
  const st=raw.prepare("INSERT OR IGNORE INTO quorum_candles VALUES(?,?,?,?,?,?,?,?,0)");
  j.candles.slice(0,200).forEach(([ts,o,h,l,c])=>st.run("US30","DERIV_PUBLIC",300,ts,o,h,l,c));
  const out=await evaluateRules(db,j.candles[199][0]+301,only("us30_weekly_dip").concat(only("us30_all_day_long")));
  assert.equal(out.filter(x=>x[0]==="DERIV_PUBLIC").length,0);
  assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_rule_state WHERE provider='DERIV_PUBLIC'").get().n,0);
});
