import test from "node:test";import assert from "node:assert/strict";import {DatabaseSync} from "node:sqlite";import {readFileSync} from "node:fs";
import {evaluateRules,RULES} from "./rule-runner.mjs";
function fakeD1(){const raw=new DatabaseSync(":memory:");
  raw.exec("CREATE TABLE quorum_candles(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,epoch INTEGER,open REAL,high REAL,low REAL,close REAL,volume REAL,PRIMARY KEY(symbol,provider,timeframe_seconds,epoch))");
  raw.exec(readFileSync(new URL("./rules-schema.sql",import.meta.url),"utf8"));raw.exec(readFileSync(new URL("./seed-schema.sql",import.meta.url),"utf8"));
  const db={prepare(sql){let a=[];const st=raw.prepare(sql);return {bind(...x){a=x;return this},async first(){return st.get(...a)??null},async all(){return {results:st.all(...a)}},async run(){const r=st.run(...a);return {meta:{changes:r.changes}}},_run(){st.run(...a)}}},
    async batch(list){for(const s of list)s._run();}};
  return {raw,db};}
const only=name=>RULES.filter(r=>r.rule===name);
const day=ts=>Math.floor((ts+3600)/86400);
// A flat series around 100, with one candle closing at `close` at the given open time.
function setup(symbol,seedDays,mondayOpenUtc,close){
  const {raw,db}=fakeD1();
  const st=raw.prepare("INSERT INTO quorum_candles VALUES(?,?,?,?,?,?,?,?,0)");
  for(let t=mondayOpenUtc-3600;t<mondayOpenUtc;t+=300)st.run(symbol,"BIQUOTE_AGGREGATE",300,t,100,101,99,100);
  st.run(symbol,"BIQUOTE_AGGREGATE",300,mondayOpenUtc,100,101,close-1,close);
  const first=day(mondayOpenUtc-3600),sd=raw.prepare("INSERT INTO quorum_daily_seed VALUES(?,?,?,?)");
  for(let i=1;i<=seedDays;i++)sd.run(symbol,first-i,100,"TEST");
  return {raw,db};
}
const sigs=(raw,rule)=>raw.prepare("SELECT epoch,side,entry,stop,exit_epoch FROM quorum_rule_signals WHERE rule=?").all(rule);
const sun2300=Date.UTC(2026,11,6,23,0)/1000, mon0700=Date.UTC(2026,11,7,7,0)/1000;

test("the USTEC dip uses a 9-day average and fires once below it, exiting Wednesday 04:55 Manila",async()=>{
  const {raw,db}=setup("USTEC",9,sun2300,90);
  const now=sun2300+300+60;
  assert.deepEqual(await evaluateRules(db,now,only("ustec_weekly_dip")),[["BIQUOTE_AGGREGATE","EVALUATED","ustec_weekly_dip"]]);
  const s=sigs(raw,"ustec_weekly_dip");assert.equal(s.length,1);assert.equal(s[0].entry,90);assert.ok(Math.abs(s[0].stop-85.5)<1e-9);
  assert.equal(s[0].exit_epoch,Date.UTC(2026,11,8,20,55)/1000);
});
test("the USTEC dip waits while it has fewer than 9 daily closes",async()=>{
  const {raw,db}=setup("USTEC",5,sun2300,90);
  assert.deepEqual(await evaluateRules(db,sun2300+360,only("ustec_weekly_dip")),[["BIQUOTE_AGGREGATE","WARMING_UP","ustec_weekly_dip"]]);
  assert.equal(sigs(raw,"ustec_weekly_dip").length,0);
});
test("the DE30 dip opens Monday 15:04 Manila, uses 40 daily closes and is quiet before the German open",async()=>{
  const early=setup("DE30",40,mon0700-3600,90);
  assert.deepEqual(await evaluateRules(early.db,mon0700-3600+360,only("de30_weekly_dip")),[["BIQUOTE_AGGREGATE","OUT_OF_WINDOW","de30_weekly_dip"]]);
  assert.equal(sigs(early.raw,"de30_weekly_dip").length,0);
  const {raw,db}=setup("DE30",40,mon0700,90);
  assert.deepEqual(await evaluateRules(db,mon0700+360,only("de30_weekly_dip")),[["BIQUOTE_AGGREGATE","EVALUATED","de30_weekly_dip"]]);
  const s=sigs(raw,"de30_weekly_dip");assert.equal(s.length,1);assert.equal(s[0].exit_epoch,Date.UTC(2026,11,8,20,55)/1000);
  const few=setup("DE30",20,mon0700,90);
  assert.deepEqual(await evaluateRules(few.db,mon0700+360,only("de30_weekly_dip")),[["BIQUOTE_AGGREGATE","WARMING_UP","de30_weekly_dip"]]);
});
