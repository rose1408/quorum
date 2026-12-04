import test from "node:test";import assert from "node:assert/strict";import {DatabaseSync} from "node:sqlite";import {readFileSync} from "node:fs";
import {collectArchive} from "./worker.mjs";
import {gapRanges} from "./v12-acceptance.mjs";
import {NY17} from "./session-calendar.mjs";

const TF=300,D=86400;
const sql=f=>readFileSync(new URL(f,import.meta.url),"utf8").split("\n").filter(l=>!l.startsWith("--")).join("\n");
function world(){
  const raw=new DatabaseSync(":memory:");
  // Only the production DDL for the tables the repair path touches (the full files also reference unrelated tables).
  const ddl=(f,name)=>sql(f).match(new RegExp("CREATE TABLE IF NOT EXISTS "+name+"\\([^;]*\\);"))[0];
  raw.exec(ddl("./v91-schema.sql","quorum_provider_gateway"));raw.exec(ddl("./v12-schema.sql","quorum_v12_history"));raw.exec(ddl("./v12.1-schema.sql","quorum_v12_repairs"));
  raw.exec(`CREATE TABLE quorum_markets(symbol TEXT,provider TEXT,provider_symbol TEXT,timeframe_seconds INTEGER,enabled INTEGER);
   CREATE TABLE quorum_collectors(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,status TEXT,last_success_at INTEGER,last_attempt_at INTEGER,last_candle_epoch INTEGER,failure_count INTEGER DEFAULT 0,PRIMARY KEY(symbol,provider,timeframe_seconds));
   CREATE TABLE quorum_candles(symbol TEXT NOT NULL,provider TEXT NOT NULL,timeframe_seconds INTEGER NOT NULL,epoch INTEGER NOT NULL,open REAL,high REAL,low REAL,close REAL,volume REAL,PRIMARY KEY(symbol,provider,timeframe_seconds,epoch));
   CREATE TABLE quorum_system_events(id INTEGER PRIMARY KEY AUTOINCREMENT,event_type TEXT,component TEXT,severity TEXT,message TEXT,created_at INTEGER DEFAULT (unixepoch()));`);
  return raw;
}
const db=raw=>({prepare(s){const st=raw.prepare(s);let a=[];const o={bind(...x){a=x;return o},async all(){return {results:st.all(...a)}},async first(){return st.get(...a)??null},async run(){const r=st.run(...a);return {meta:{changes:r.changes}}}};return o;},
  async batch(l){return l.map(s=>{const r=s.run?.();return r;});}});

// 2026-12-04 12:00 UTC is a Friday inside open time; hours divisible by 6 are the boundary scan hours.
const DAY=Date.UTC(2026,11,1)/1000,HOLE_FROM=DAY+8*3600+5*60,HOLE_BARS=4;
function seed(raw,now,{stream="XAUUSD"}={}){
  const P="BIQUOTE_AGGREGATE";
  for(const [s,tf] of [["BTCUSD",300],["US30",300],["XAUUSD",300],["XAUUSD",900]]   /* the four live Biquote streams */){
    raw.prepare("INSERT INTO quorum_markets VALUES (?,?,?,?,1)").run(s,P,s,tf);
    raw.prepare("INSERT INTO quorum_collectors VALUES (?,?,?,'ONLINE',?,?,?,0)").run(s,P,tf,now-60,now-60,now-300);
  }
  raw.prepare("INSERT INTO quorum_provider_gateway(provider,status,reason,failures,next_probe_at,lease_until,updated_at) VALUES (?,?,?,?,?,?,?)").run(P,"CLOSED","OK",0,0,0,now);
  raw.prepare("INSERT INTO quorum_v12_history(symbol,provider,timeframe_seconds,next_end,status,updated_at,pages,empty_pages) VALUES (?,?,?,?,?,?,?,?)").run(stream,P,TF,DAY,"ARCHIVE_BOUNDARY_UNVERIFIED",now,4,3);
  const ins=raw.prepare("INSERT INTO quorum_candles(symbol,provider,timeframe_seconds,epoch,open,high,low,close) VALUES (?,?,?,?,100,101,99,100.5)");
  for(let t=DAY+6*3600;t<DAY+12*3600;t+=TF)if(t<HOLE_FROM||t>=HOLE_FROM+HOLE_BARS*TF)ins.run(stream,P,TF,t);
}
// A `now` at minute 7 of a quarter-hour slot whose rotation picks XAUUSD 300 (index 2 of BTCUSD/300, US30/300, XAUUSD/300, XAUUSD/900)
// and whose rotation round is a boundary scan round (every sixth round). Each market is visited once per round (one hour with four markets).
function pickNow(){for(let t=Date.UTC(2026,11,4,0,7);t<Date.UTC(2026,11,5);t+=900000){const slot=Math.floor(t/1000/900);if(slot%4===2&&Math.floor(slot/4)%6===0)return t/1000;}throw Error("no slot");}
const page=bars=>Response.json({symbol:"XAUUSD",interval:"5m",bars});
const bar=t=>({isOpen:false,openTime:new Date(t*1000).toISOString().replace(".000Z","Z"),open:100,high:102,low:99,close:101});
const withFetch=async(fn,handler)=>{const o=globalThis.fetch;const calls=[];globalThis.fetch=async(u)=>{calls.push(String(u));return handler(u);};try{return await fn(calls);}finally{globalThis.fetch=o;}};

test("gapRanges lists every hole the calendar cannot explain and skips closures",()=>{
  const rows=a=>a.map(epoch=>({epoch}));
  const hole=gapRanges(rows([DAY+8*3600,DAY+8*3600+TF,DAY+8*3600+6*TF]),TF,DAY+3*D,NY17,7*D);
  assert.deepEqual(hole.map(x=>[x.from,x.bars]),[[DAY+8*3600+2*TF,4]]);
  const closure=gapRanges(rows([DAY+21*3600+50*60,DAY+21*3600+55*60,DAY+23*3600]),TF,DAY+3*D,NY17,7*D);
  assert.deepEqual(closure,[],"the daily 17:00 ET break is not a hole to repair");});

test("a boundary stream still repairs an old hole, stores only what the provider returned, and records the attempt",async()=>{
  const raw=world(),now=pickNow();seed(raw,now);
  const returned=[HOLE_FROM,HOLE_FROM+TF]; // provider has only two of the four missing bars
  await withFetch(async()=>{const r=await collectArchive({RESEARCH_DB:db(raw)},now);assert.equal(r,"GAP_REPAIR_PAGE_STORED");},()=>page(returned.map(bar)));
  const got=raw.prepare("SELECT epoch FROM quorum_candles WHERE epoch>=? AND epoch<? ORDER BY epoch").all(HOLE_FROM,HOLE_FROM+HOLE_BARS*TF).map(r=>r.epoch);
  assert.deepEqual(got,returned,"nothing was invented for the two bars the provider did not have");
  const rep=raw.prepare("SELECT from_epoch,status,inserted FROM quorum_v12_repairs").all();
  assert.equal(rep.length,1);assert.equal(rep[0].from_epoch,HOLE_FROM);assert.equal(rep[0].inserted,2);});

test("an empty provider answer fabricates nothing and is not asked again within a day",async()=>{
  const raw=world(),now=pickNow();seed(raw,now);
  const before=raw.prepare("SELECT COUNT(*) n FROM quorum_candles").get().n;
  await withFetch(async(calls)=>{
    assert.equal(await collectArchive({RESEARCH_DB:db(raw)},now),"GAP_REPAIR_EMPTY_UNVERIFIED");assert.equal(calls.length,1);
    raw.prepare("UPDATE quorum_provider_gateway SET next_probe_at=0,lease_until=0");
    assert.equal(await collectArchive({RESEARCH_DB:db(raw)},now+6*3600),null,"boundary stream with nothing new to ask returns without calling the provider");
    assert.equal(calls.length,1);
  },()=>page([]));
  assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_candles").get().n,before);
  assert.equal(raw.prepare("SELECT status FROM quorum_v12_repairs").get().status,"GAP_REPAIR_EMPTY_UNVERIFIED");});

test("outside its six-hourly scan round a boundary stream does no work and reads nothing",async()=>{
  const raw=world(),now=pickNow()+3600;seed(raw,now);
  await withFetch(async(calls)=>{assert.equal(await collectArchive({RESEARCH_DB:db(raw)},now),null);assert.equal(calls.length,0);},()=>page([]));});

test("with four live streams every 300 s stream gets its boundary repair within six hours (a fixed three-market assumption once starved all of them)",async()=>{
  for(const stream of ["BTCUSD","US30","XAUUSD"]){
    const start=pickNow();let stored=null;
    for(let t=start-2*3600;t<start+6*3600&&!stored;t+=900){          // minute-7 slots across a window longer than six hours
      const raw=world();seed(raw,t,{stream});
      await withFetch(async()=>{const r=await collectArchive({RESEARCH_DB:db(raw)},t);if(String(r).startsWith("GAP_REPAIR"))stored=t;},()=>Response.json({symbol:stream,interval:"5m",bars:[]}));
    }
    assert.ok(stored,stream+" was never selected for boundary repair");
  }});
