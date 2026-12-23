import test from "node:test";import assert from "node:assert/strict";import {readFileSync} from "node:fs";import {DatabaseSync} from "node:sqlite";
import {evaluateVta,vtaSummary,closedHours} from "./vta-runner.mjs";
import {runPaper,stallSignals,hypershotSignals,asiaSignals,h1Bars,h1Trend} from "./vta.mjs";

// A small D1 stand-in over node:sqlite with the calls the runner uses (prepare/bind/first/all/run, batch) and a rows-read tally.
function d1(raw){const tally={reads:0};const stmt=(sql,p=[])=>({bind:(...q)=>stmt(sql,q),
  first:async()=>{const r=raw.prepare(sql).get(...p)??null;tally.reads+=r?1:0;return r;},
  all:async()=>{const r=raw.prepare(sql).all(...p);tally.reads+=r.length;return {results:r};},
  run:async()=>raw.prepare(sql).run(...p),_exec:()=>raw.prepare(sql).run(...p)});
  return {prepare:sql=>stmt(sql),batch:async list=>{raw.exec("BEGIN");try{for(const s of list)s._exec();raw.exec("COMMIT");}catch(e){raw.exec("ROLLBACK");throw e;}return list.map(()=>({success:true}));},tally};}
function world(){const raw=new DatabaseSync(":memory:");
  raw.exec("CREATE TABLE quorum_candles(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,epoch INTEGER,open REAL,high REAL,low REAL,close REAL,PRIMARY KEY(symbol,provider,timeframe_seconds,epoch))");
  raw.exec(readFileSync(new URL("./vta-schema.sql",import.meta.url),"utf8"));
  return raw;}
const fx=JSON.parse(readFileSync(new URL("./fixtures/vta-synthetic.json",import.meta.url)));
const m5all=fx.m5.map(([ts,open,high,low,close])=>({ts,open,high,low,close}));
const toM15=m5=>{const out=[];for(const x of m5){const b=Math.floor(x.ts/900)*900,last=out[out.length-1];
  if(last&&last.ts===b){last.high=Math.max(last.high,x.high);last.low=Math.min(last.low,x.low);last.close=x.close;}else out.push({ts:b,open:x.open,high:x.high,low:x.low,close:x.close});}return out;};

test("closedHours waits for the :45 quarter unless a later hour exists",()=>{
  const q=(ts,c)=>({ts,open:c,high:c,low:c,close:c});
  assert.deepEqual(closedHours([q(0,1),q(900,2),q(1800,3)]),[]);
  assert.deepEqual(closedHours([q(0,1),q(900,2),q(1800,3),q(2700,4)]),[{ts:0,close:4}]);
  assert.deepEqual(closedHours([q(0,1),q(3600,5)]),[{ts:0,close:1}]);});

test("the scheduled runner books the same paper trades as a full replay (candles arriving one at a time)",async()=>{
  const m5=m5all.slice(0,40*288),m15=toM15(m5),raw=world(),db=d1(raw);
  const ins=raw.prepare("INSERT OR REPLACE INTO quorum_candles VALUES ('XAUUSD','BIQUOTE_AGGREGATE',?,?,?,?,?,?)");
  let q=0;
  for(const c of m5){
    ins.run(300,c.ts,c.open,c.high,c.low,c.close);
    // an M15 candle is stored once its last M5 candle closed (the collector stores closed candles only)
    while(q<m15.length&&m15[q].ts+900<=c.ts+300){const x=m15[q++];ins.run(900,x.ts,x.open,x.high,x.low,x.close);}
    await evaluateVta(db,c.ts+300+60);
  }
  const trend=h1Trend(h1Bars(m5));
  for(const [rule,candles,fn] of [["vta_momentum_stall",m5,stallSignals],["vta_hypershot",m5,hypershotSignals],["vta_asia_breakout",m15,asiaSignals]]){
    const {trades,open}=runPaper(rule,candles,fn(candles,trend));
    const booked=raw.prepare("SELECT entry_epoch,side,status,r,bars FROM quorum_vta_trades WHERE rule=? ORDER BY entry_epoch").all(rule);
    const expect=trades.concat(open?[open]:[]);
    // the worker starts trading once 200 closed H1 bars exist; compare from there
    const start=booked.length?booked[0].entry_epoch:Infinity,exp=expect.filter(t=>t.entry_epoch>=start);
    assert.equal(booked.length,exp.length,`${rule}: ${booked.length} booked vs ${exp.length} replayed`);
    booked.forEach((b,k)=>{assert.equal(b.entry_epoch,exp[k].entry_epoch);assert.equal(b.side,exp[k].side);assert.equal(b.status,exp[k].status);
      if(b.status!=="OPEN")assert.ok(Math.abs(b.r-exp[k].r)<1e-9,`${rule} R at ${b.entry_epoch}`);});
    assert.ok(booked.length>0,`${rule}: no paper trades booked`);
  }
  const s=await vtaSummary(db);assert.equal(s.length,5);assert.ok(s.every(x=>x.backtest&&x.all.trades>=0));
  const sig=raw.prepare("SELECT COUNT(*) n FROM quorum_vta_signals").get().n;assert.ok(sig>0);
  assert.ok(s.slice(0,3).every(x=>x.status&&["EVALUATED","OUT_OF_WINDOW"].includes(x.status.status)),JSON.stringify(s.map(x=>x.status)));  // US30 overnight: no US30 candles in this gold fixture
  // read budget: average rows read per scheduled run stays small
  console.log("rows read per run",(db.tally.reads/m5.length).toFixed(0));assert.ok(db.tally.reads/m5.length<700,`rows read per run: ${db.tally.reads/m5.length}`);
});

test("live only: a first run on stored history books no signal and no trade",async()=>{
  const m5=m5all.slice(0,40*288),m15=toM15(m5),raw=world(),db=d1(raw);
  const ins=raw.prepare("INSERT OR REPLACE INTO quorum_candles VALUES ('XAUUSD','BIQUOTE_AGGREGATE',?,?,?,?,?,?)");
  for(const c of m5)ins.run(300,c.ts,c.open,c.high,c.low,c.close);for(const x of m15)ins.run(900,x.ts,x.open,x.high,x.low,x.close);
  const last=m5[m5.length-1].ts;
  await evaluateVta(db,last+300+3600);   // one hour after the last candle closed
  assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_vta_signals").get().n,0);
  assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_vta_trades").get().n,0);
});

test("live only: candles that arrive after an outage open nothing, but an open trade is still closed on them",async()=>{
  const m5=m5all.slice(0,40*288),m15=toM15(m5),raw=world(),db=d1(raw);
  const ins=raw.prepare("INSERT OR REPLACE INTO quorum_candles VALUES ('XAUUSD','BIQUOTE_AGGREGATE',?,?,?,?,?,?)");
  let q=0,outageFrom=null,booked=null;
  const trend=h1Trend(h1Bars(m5)),sigTimes=new Set(stallSignals(m5,trend).concat(hypershotSignals(m5,trend)).map(s=>m5[s.i].ts));
  for(let k=0;k<m5.length;k++){
    const c=m5[k];ins.run(300,c.ts,c.open,c.high,c.low,c.close);
    while(q<m15.length&&m15[q].ts+900<=c.ts+300){const x=m15[q++];ins.run(900,x.ts,x.open,x.high,x.low,x.close);}
    if(outageFrom===null){
      await evaluateVta(db,c.ts+360);
      const open=raw.prepare("SELECT rule,entry_epoch FROM quorum_vta_trades WHERE status='OPEN'").get();
      if(open&&k>20*288){outageFrom=k;booked=open;}   // a trade is open: the worker now goes down for 6 hours
    }else if(k===outageFrom+72){await evaluateVta(db,c.ts+360);break;}
  }
  assert.ok(booked,"an open trade should occur in the fixture");
  const after=raw.prepare("SELECT status FROM quorum_vta_trades WHERE rule=? AND entry_epoch=?").get(booked.rule,booked.entry_epoch);
  assert.notEqual(after.status,"OPEN","the open trade is managed on the candles stored during the outage");
  const gapStart=m5[outageFrom].ts,gapEnd=m5[outageFrom+72].ts-900;  // all but the last 15 minutes were missed
  const late=raw.prepare("SELECT COUNT(*) n FROM quorum_vta_signals WHERE epoch>? AND epoch<?").get(gapStart,gapEnd).n;
  const lateTrades=raw.prepare("SELECT COUNT(*) n FROM quorum_vta_trades WHERE entry_epoch>? AND entry_epoch<?").get(gapStart,gapEnd).n;
  assert.equal(late,0);assert.equal(lateTrades,0);
  const missed=[...sigTimes].filter(t=>t>gapStart&&t<gapEnd).length;
  assert.ok(missed>0,"the outage window must contain signals for this test to mean anything");
});

test("summary shows the last signal from the signal record",async()=>{
  const raw=world(),db=d1(raw);
  raw.prepare("INSERT INTO quorum_vta_signals VALUES ('vta_asia_breakout',1797932700,900,-1,1,2,0,1,NULL,1)").run();
  raw.prepare("INSERT INTO quorum_vta_state VALUES ('status:vta_asia_breakout','{\"bars\":4,\"last\":1797950700,\"status\":\"EVALUATED\",\"lastSignal\":null}',1)").run();
  const s=await vtaSummary(db);assert.equal(s[0].status.lastSignal,1797932700);assert.equal(s[1].status,null);
});
