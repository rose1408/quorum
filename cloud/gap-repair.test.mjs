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

// Scheduler tests run against the production DDL and a stubbed provider. Time is a Friday inside open hours.
const DAY=Date.UTC(2026,11,1)/1000,HOLE_FROM=DAY+8*3600+900,HOLE_BARS=4,P="BIQUOTE_AGGREGATE";
const T0=Date.UTC(2026,11,4,12,7)/1000;                       // minute 7 of a quarter hour: the only minute archive work may run
const SLOT=900;
function addStream(raw,s,tf,now,{history=true,hole=true}={}){
  raw.prepare("INSERT INTO quorum_markets VALUES (?,?,?,?,1)").run(s,P,s,tf);
  raw.prepare("INSERT INTO quorum_collectors VALUES (?,?,?,'ONLINE',?,?,?,0)").run(s,P,tf,now-60,now-60,now-300);
  if(history)raw.prepare("INSERT INTO quorum_v12_history(symbol,provider,timeframe_seconds,next_end,status,updated_at,pages,empty_pages) VALUES (?,?,?,?,?,?,?,?)").run(s,P,tf,DAY,"ARCHIVE_BOUNDARY_UNVERIFIED",1,4,3);
  const ins=raw.prepare("INSERT OR IGNORE INTO quorum_candles(symbol,provider,timeframe_seconds,epoch,open,high,low,close) VALUES (?,?,?,?,100,101,99,100.5)");
  for(let t=DAY+6*3600;t<DAY+12*3600;t+=tf)if(!hole||t<HOLE_FROM||t>=HOLE_FROM+HOLE_BARS*tf)ins.run(s,P,tf,t);
}
function seed(raw,streams,now=T0){
  raw.prepare("INSERT INTO quorum_provider_gateway(provider,status,reason,failures,next_probe_at,lease_until,updated_at) VALUES (?,?,?,?,?,?,?)").run(P,"CLOSED","OK",0,0,0,now);
  for(const [s,tf] of streams)addStream(raw,s,tf,now);
}
const fresh=(raw,now)=>raw.prepare("UPDATE quorum_collectors SET last_success_at=?,last_attempt_at=?").run(now-60,now-60);
// Provider stub: answers every request with the closed bars of the requested range on the stream's own grid, like a healthy provider.
function provider({answer=null,status=200,headers={}}={}){
  const calls=[];
  const handler=u=>{const url=new URL(String(u));const sym=url.pathname.split("/")[2],tf=url.searchParams.get("interval")==="15m"?900:300;calls.push({sym,tf,from:url.searchParams.get("from")});
    if(status!==200)return new Response("x",{status,headers});
    const a=Math.floor(Date.parse(url.searchParams.get("from"))/1000),b=Math.floor(Date.parse(url.searchParams.get("to"))/1000);
    const bars=answer?answer(sym,tf,a,b):[];if(bars===null)return Response.json({symbol:sym,interval:url.searchParams.get("interval"),bars:[]});
    return Response.json({symbol:sym,interval:url.searchParams.get("interval"),bars});};
  return {calls,handler};
}
const bar=t=>({isOpen:false,openTime:new Date(t*1000).toISOString().replace(".000Z","Z"),open:100,high:102,low:99,close:101});
const fullRange=(sym,tf,a,b)=>{const out=[];for(let t=Math.ceil(a/tf)*tf;t<=b;t+=tf)out.push(bar(t));return out;};
const withFetch=async(fn,handler)=>{const o=globalThis.fetch;globalThis.fetch=async u=>handler(u);try{return await fn();}finally{globalThis.fetch=o;}};
const run=(raw,now)=>collectArchive({RESEARCH_DB:db(raw)},now);
const holeCount=(raw,s,tf)=>raw.prepare("SELECT COUNT(*) n FROM quorum_candles WHERE symbol=? AND timeframe_seconds=? AND epoch>=? AND epoch<?").get(s,tf,HOLE_FROM,HOLE_FROM+HOLE_BARS*tf).n;
const STREAMS=[["BTCUSD",300],["US30",300],["XAUUSD",300],["XAUUSD",900]];                      // the four streams the provider allow-list permits
const MANY=Array.from({length:9},(_,i)=>["FIX"+i,300]);                                         // fixtures for selection fairness at any count (the provider allow-list is exercised separately)

test("gapRanges lists every hole the calendar cannot explain and skips closures",()=>{
  const rows=a=>a.map(epoch=>({epoch}));
  const hole=gapRanges(rows([DAY+8*3600,DAY+8*3600+TF,DAY+8*3600+6*TF]),TF,DAY+3*D,NY17,7*D);
  assert.deepEqual(hole.map(x=>[x.from,x.bars]),[[DAY+8*3600+2*TF,4]]);
  const closure=gapRanges(rows([DAY+21*3600+50*60,DAY+21*3600+55*60,DAY+23*3600]),TF,DAY+3*D,NY17,7*D);
  assert.deepEqual(closure,[],"the daily 17:00 ET break is not a hole to repair");});


// ---- scheduler: independent of the number of enabled streams ----
for(const n of [1,3,4]){
  test(n+" enabled stream(s): every stream is repaired within one rotation, one provider call per slot, no duplicates",async()=>{
    const streams=STREAMS.slice(0,n),raw=world();seed(raw,streams);const pv=provider({answer:fullRange});
    await withFetch(async()=>{
      for(let k=0;k<n+2;k++){const now=T0+k*SLOT;fresh(raw,now);const before=pv.calls.length;await run(raw,now);assert.ok(pv.calls.length-before<=1,"at most one provider call per slot");}
    },pv.handler);
    for(const [s,tf] of streams)assert.equal(holeCount(raw,s,tf),HOLE_BARS,s+"/"+tf+" repaired");
    assert.equal(pv.calls.length,n,"exactly one call per stream: nothing is asked twice");
    const total=raw.prepare("SELECT COUNT(*) n FROM quorum_candles").get().n;
    await withFetch(async()=>{for(let k=0;k<2*n;k++){const now=T0+(n+2+k)*SLOT;fresh(raw,now);await run(raw,now);}},pv.handler);
    assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_candles").get().n,total,"re-running never duplicates or adds candles");
    assert.equal(pv.calls.length,n,"nothing left to ask within the six hour window");
  });
}

test("zero enabled streams: no work, no provider call, no error",async()=>{
  const raw=world();seed(raw,[]);const pv=provider({answer:fullRange});
  await withFetch(async()=>{assert.equal(await run(raw,T0),null);},pv.handler);assert.equal(pv.calls.length,0);});

test("only minute 7 of a quarter hour may run history; any other minute never calls the provider",async()=>{
  const raw=world();seed(raw,STREAMS.slice(0,3));const pv=provider({answer:fullRange});
  await withFetch(async()=>{for(let k=0;k<15;k++){const now=T0-7*60+k*60;fresh(raw,now);if(k!==7)assert.equal(await run(raw,now),null);}},pv.handler);
  assert.equal(pv.calls.length,0);});

test("history never replaces current collection: a stale or offline stream blocks it entirely",async()=>{
  const raw=world();seed(raw,STREAMS.slice(0,3));const pv=provider({answer:fullRange});
  await withFetch(async()=>{
    raw.prepare("UPDATE quorum_collectors SET last_success_at=? WHERE symbol='US30'").run(T0-241);
    assert.equal(await run(raw,T0),null);
    fresh(raw,T0);raw.prepare("UPDATE quorum_collectors SET status='ERROR' WHERE symbol='US30'").run();
    assert.equal(await run(raw,T0),null);},pv.handler);
  assert.equal(pv.calls.length,0);});

test("selection is fair for any number of enabled streams (five or more included): each is picked once per rotation, none twice before all",async()=>{
  for(const n of [5,6,9]){
    const raw=world();seed(raw,MANY.slice(0,n));const pv=provider({answer:fullRange});
    await withFetch(async()=>{for(let k=0;k<n;k++){const now=T0+k*SLOT;fresh(raw,now);raw.prepare("UPDATE quorum_provider_gateway SET status='CLOSED',failures=0,next_probe_at=0,lease_until=0").run();await run(raw,now);}},pv.handler);
    assert.deepEqual([...new Set(pv.calls.map(c=>c.sym))].sort(),MANY.slice(0,n).map(x=>x[0]).sort(),n+" streams: everyone was called");
    assert.equal(pv.calls.length,n,n+" streams: exactly one call each, one per slot");
  }});

test("streams enabled and disabled during rotation: nobody is skipped or starved, a disabled stream is never called",async()=>{
  const raw=world();seed(raw,STREAMS.slice(0,3));const pv=provider({answer:fullRange});
  await withFetch(async()=>{
    fresh(raw,T0);await run(raw,T0);fresh(raw,T0+SLOT);await run(raw,T0+SLOT);                                  // two of three done
    raw.prepare("UPDATE quorum_markets SET enabled=0 WHERE symbol='US30'").run();                              // one disabled mid-rotation
    addStream(raw,"XAUUSD",900,T0+2*SLOT,{history:false});                                                      // a new stream with no history row
    for(let k=2;k<10;k++){const now=T0+k*SLOT;fresh(raw,now);await run(raw,now);}
  },pv.handler);
  for(const [s,tf] of [["BTCUSD",300],["XAUUSD",300],["XAUUSD",900]])assert.equal(holeCount(raw,s,tf),HOLE_BARS,s+"/"+tf+" repaired");
  assert.ok(pv.calls.filter(c=>c.sym==="US30").length<=1,"US30 was only called before it was disabled");
  assert.ok(pv.calls.some(c=>c.sym==="XAUUSD"&&c.tf===900),"a newly enabled stream without a history row is served");
  raw.prepare("UPDATE quorum_markets SET enabled=1 WHERE symbol='US30'").run();
  await withFetch(async()=>{for(let k=10;k<14;k++){const now=T0+k*SLOT;fresh(raw,now);await run(raw,now);}},pv.handler);
  assert.equal(holeCount(raw,"US30",300),HOLE_BARS,"re-enabling a stream brings it back into the rotation");});

test("restart: the schedule lives in the database, so a fresh process continues where the last one stopped",async()=>{
  const raw=world();seed(raw,STREAMS.slice(0,4));const pv=provider({answer:fullRange});
  await withFetch(async()=>{fresh(raw,T0);await run(raw,T0);fresh(raw,T0+SLOT);await run(raw,T0+SLOT);},pv.handler);
  const first=pv.calls.map(c=>c.sym+c.tf);
  const pv2=provider({answer:fullRange});                                                                      // "new process": nothing but the database carries over
  await withFetch(async()=>{for(let k=2;k<7;k++){const now=T0+k*SLOT;fresh(raw,now);await run(raw,now);}},pv2.handler);
  const second=pv2.calls.map(c=>c.sym+c.tf);
  assert.equal(new Set([...first,...second]).size,4,"the four streams were each called exactly once across the restart");
  assert.equal(first.length+second.length,4);});

test("an interrupted attempt writes nothing and is retried; the claim lease expires by itself",async()=>{
  const raw=world();seed(raw,STREAMS.slice(0,2));const pv=provider({answer:fullRange});
  raw.prepare("UPDATE quorum_provider_gateway SET lease_until=?").run(T0+90);                                  // a worker died holding the lease
  await withFetch(async()=>{
    fresh(raw,T0);assert.equal(await run(raw,T0),null,"still leased: no call");assert.equal(pv.calls.length,0);
    fresh(raw,T0+SLOT);assert.equal(typeof await run(raw,T0+SLOT),"string");},pv.handler);
  assert.equal(pv.calls.length,1);
  assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_v12_repairs WHERE from_epoch>0").get().n,1);});

test("rate limit: a 429 opens the gateway for its Retry-After, no stream is called meanwhile, the failed attempt is recorded and the schedule recovers",async()=>{
  const raw=world();seed(raw,STREAMS.slice(0,3));
  const limited=provider({status:429,headers:{"Retry-After":"1800"}});
  await withFetch(async()=>{fresh(raw,T0);assert.match(String(await run(raw,T0)),/BIQUOTE_HTTP_429/);},limited.handler);
  const gate=raw.prepare("SELECT status,next_probe_at FROM quorum_provider_gateway").get();
  assert.equal(gate.status,"OPEN");assert.ok(gate.next_probe_at>=T0+1800);
  const quiet=provider({answer:fullRange});
  await withFetch(async()=>{for(let k=1;k<=3;k++){fresh(raw,T0+k*SLOT);assert.equal(await run(raw,T0+k*SLOT),null);}},quiet.handler);
  assert.equal(quiet.calls.length,0,"respects the provider's own cooldown");
  assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_v12_repairs WHERE status LIKE 'BIQUOTE_HTTP_429'").get().n,1);
  raw.prepare("UPDATE quorum_provider_gateway SET status='CLOSED',failures=0").run();                           // the collector's own probe closes the gateway after recovery
  await withFetch(async()=>{for(let k=4;k<12;k++){const now=T0+k*SLOT+1800;fresh(raw,now);await run(raw,now);}},quiet.handler);
  assert.ok(quiet.calls.length>=2&&quiet.calls.length<=3,"the other streams continue; the failed gap is not hammered");});

test("an outage (network error) is recorded, backs off, and fabricates nothing",async()=>{
  const raw=world();seed(raw,STREAMS.slice(0,2));const before=raw.prepare("SELECT COUNT(*) n FROM quorum_candles").get().n;
  const r=await withFetch(async()=>{fresh(raw,T0);return run(raw,T0);},()=>{throw new TypeError("fetch failed");});
  assert.match(String(r),/^BIQUOTE_/);assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_candles").get().n,before);
  assert.equal(raw.prepare("SELECT status FROM quorum_provider_gateway").get().status,"OPEN");});

test("a stream with no history checkpoint (BTCUSD style) archives progressively, bounded to one page per slot, alongside repairs",async()=>{
  const raw=world();raw.prepare("INSERT INTO quorum_provider_gateway(provider,status,reason,failures,next_probe_at,lease_until,updated_at) VALUES (?,?,?,?,?,?,?)").run(P,"CLOSED","OK",0,0,0,T0);
  addStream(raw,"BTCUSD",300,T0,{history:false,hole:false});addStream(raw,"US30",300,T0);
  const pv=provider({answer:fullRange});
  await withFetch(async()=>{for(let k=0;k<6;k++){const now=T0+k*SLOT;fresh(raw,now);await run(raw,now);}},pv.handler);
  assert.ok(pv.calls.length<=6,"never more than one call per slot");
  assert.equal(holeCount(raw,"US30",300),HOLE_BARS,"the repair is not starved by the backfill");
  assert.ok(raw.prepare("SELECT COUNT(*) n FROM quorum_candles WHERE symbol='BTCUSD' AND epoch<?").get(DAY+6*3600).n>0,"older genuine provider candles were added");
  assert.ok(raw.prepare("SELECT pages FROM quorum_v12_history WHERE symbol='BTCUSD'").get().pages>=3,"the archive checkpoint advanced");});

test("a boundary stream with nothing to repair is not re-scanned for six hours and does not block the others",async()=>{
  const raw=world();seed(raw,STREAMS.slice(0,3));const pv=provider({answer:fullRange});
  await withFetch(async()=>{for(let k=0;k<8;k++){const now=T0+k*SLOT;fresh(raw,now);await run(raw,now);}},pv.handler);
  const calls=pv.calls.length;
  await withFetch(async()=>{for(let k=8;k<8+20;k++){const now=T0+k*SLOT;fresh(raw,now);await run(raw,now);}},pv.handler);
  assert.equal(pv.calls.length,calls,"within six hours: no further provider calls, no rescans");
  assert.ok(raw.prepare("SELECT COUNT(*) n FROM quorum_v12_repairs WHERE from_epoch=0").get().n<=3,"one marker row per stream");});

test("the provider returning nothing keeps the defect: nothing is invented and the answer is re-asked at most once a day",async()=>{
  const raw=world();seed(raw,STREAMS.slice(0,1));const pv=provider({answer:()=>null});const before=raw.prepare("SELECT COUNT(*) n FROM quorum_candles").get().n;
  await withFetch(async()=>{
    fresh(raw,T0);assert.equal(await run(raw,T0),"GAP_REPAIR_EMPTY_UNVERIFIED:1");
    for(let k=1;k<=95;k++){const now=T0+k*SLOT;fresh(raw,now);await run(raw,now);}},pv.handler);
  assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_candles").get().n,before);
  assert.ok(pv.calls.length<=2,"asked once, and at most once more after a day");});

test("the provider answering only part of a hole stores only those bars",async()=>{
  const raw=world();seed(raw,STREAMS.slice(0,1));const keep=[HOLE_FROM,HOLE_FROM+TF];
  const pv=provider({answer:()=>keep.map(bar)});
  await withFetch(async()=>{fresh(raw,T0);assert.equal(await run(raw,T0),"GAP_REPAIR_PAGE_STORED");},pv.handler);
  const got=raw.prepare("SELECT epoch FROM quorum_candles WHERE epoch>=? AND epoch<? ORDER BY epoch").all(HOLE_FROM,HOLE_FROM+HOLE_BARS*TF).map(r=>r.epoch);
  assert.deepEqual(got,keep);
  const rep=raw.prepare("SELECT from_epoch,inserted FROM quorum_v12_repairs WHERE from_epoch>0").all();assert.equal(rep.length,1);assert.equal(rep[0].inserted,2);});

test("a market closure does not block repair: streams whose last poll succeeded but returned no newer bar still allow history, failed polls do not",async()=>{
  const raw=world();seed(raw,STREAMS.slice(0,3));const pv=provider({answer:fullRange});
  await withFetch(async()=>{
    fresh(raw,T0);raw.prepare("UPDATE quorum_collectors SET status='STALE_OR_MARKET_CLOSED_UNVERIFIED' WHERE symbol IN ('US30','XAUUSD')").run();
    assert.equal(typeof await run(raw,T0),"string","weekend or daily break: history runs");
    fresh(raw,T0+SLOT);raw.prepare("UPDATE quorum_collectors SET status='BIQUOTE_HTTP_429' WHERE symbol='US30'").run();
    assert.equal(await run(raw,T0+SLOT),null,"a failing collector still blocks history");},pv.handler);
  assert.equal(pv.calls.length,1);});

test("bounded retry: after three empty answers a gap is recorded as PROVIDER_HAS_NO_DATA and never requested again",async()=>{
  const raw=world();seed(raw,STREAMS.slice(0,1));const pv=provider({answer:()=>null});const before=raw.prepare("SELECT COUNT(*) n FROM quorum_candles").get().n;
  const results=[];
  await withFetch(async()=>{for(let d=0;d<6;d++){const now=T0+d*86400+3600;                                      // one visit per day, six days
    fresh(raw,now);results.push(await run(raw,now));}},pv.handler);
  assert.deepEqual(results.filter(Boolean).slice(0,3),["GAP_REPAIR_EMPTY_UNVERIFIED:1","GAP_REPAIR_EMPTY_UNVERIFIED:2","PROVIDER_HAS_NO_DATA"]);
  assert.equal(pv.calls.length,3,"exactly three requests in total, then none");
  assert.equal(raw.prepare("SELECT status FROM quorum_v12_repairs WHERE from_epoch>0").get().status,"PROVIDER_HAS_NO_DATA");
  assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_candles").get().n,before,"nothing invented");});
