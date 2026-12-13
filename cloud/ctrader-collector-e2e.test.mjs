import test from "node:test";import assert from "node:assert/strict";import {DatabaseSync} from "node:sqlite";import {readFileSync} from "node:fs";
import {collectCT} from "./worker.mjs";
const CT="DERIV_CTRADER_DEMO",S="STEP_INDEX",TF=300,NOW=1796800000+137;   // 137s into a slot; 1796800000/300 is an integer
const env={QUORUM_CT_ENABLED:"yes",QUORUM_CT_LOG_REDACTION_VERIFIED:"yes",QUORUM_CT_COLLECTION_ENABLED:"yes",QUORUM_CT_CLIENT_ID:"fixture-id",QUORUM_CT_CLIENT_SECRET:"fixture-secret",QUORUM_CT_VAULT_KEY:"A".repeat(43)};
const gw=readFileSync(new URL("./v91-schema.sql",import.meta.url),"utf8").match(/CREATE TABLE IF NOT EXISTS quorum_provider_gateway\([^;]*\);/)[0];
function world({enabled=1,vault="VIEW_ONLY_DEMO_VERIFIED"}={}){
  const raw=new DatabaseSync(":memory:");raw.exec(gw);
  raw.exec(`CREATE TABLE quorum_markets(symbol TEXT,provider TEXT,provider_symbol TEXT,timeframe_seconds INTEGER,enabled INTEGER);
   CREATE TABLE quorum_collectors(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,status TEXT,last_success_at INTEGER,last_attempt_at INTEGER,last_candle_epoch INTEGER,failure_count INTEGER DEFAULT 0,PRIMARY KEY(symbol,provider,timeframe_seconds));
   CREATE TABLE quorum_candles(symbol TEXT NOT NULL,provider TEXT NOT NULL,timeframe_seconds INTEGER NOT NULL,epoch INTEGER NOT NULL,open REAL,high REAL,low REAL,close REAL,volume REAL,PRIMARY KEY(symbol,provider,timeframe_seconds,epoch));
   CREATE TABLE quorum_ct_vault(id INTEGER PRIMARY KEY,cipher TEXT,status TEXT,updated_at INTEGER,lease_until INTEGER);`);
  raw.prepare("INSERT INTO quorum_provider_gateway VALUES (?,?,?,?,?,?,?)").run(CT,"OPEN","AWAITING_APPROVAL",0,0,0,0);
  raw.prepare("INSERT INTO quorum_markets VALUES (?,?,?,?,?)").run(S,CT,"Step Index",TF,enabled);
  raw.prepare("INSERT INTO quorum_ct_vault VALUES (1,'x',?,0,0)").run(vault);
  return raw;
}
const db=raw=>({prepare(s){const st=raw.prepare(s);let a=[];const o={bind(...x){a=x;return o},async all(){return {results:st.all(...a)}},async first(){return st.get(...a)??null},async run(){const r=st.run(...a);return {meta:{changes:Number(r.changes)}}}};return o},
  async batch(l){return l.map(x=>x.run())}});
const bars=(from,to,skip=[],shift=0)=>{const r=[];for(let t=from;t<to;t+=TF)if(!skip.includes(t))r.push([t,100+(t/TF)%7,101+(t/TF)%7,99,100.5+shift,null]);return r};
const vault=async(e,op)=>op({account:5,symbol:2448});
const mk=(fn)=>{const calls=[];return {calls,session:async(e,t,op)=>{calls.push(op);return fn(op)}}};
const run=(raw,now,m)=>collectCT({...env,RESEARCH_DB:db(raw)},now,{vault,session:m.session});
const count=raw=>raw.prepare("SELECT COUNT(*) n FROM quorum_candles WHERE provider=?").get(CT).n;
const end=Math.floor(NOW/TF)*TF;

test("gated: flags off, market disabled, vault not verified each fetch nothing",async()=>{
  for(const [e,w] of [[{QUORUM_CT_COLLECTION_ENABLED:"no"},world()],[{},world({enabled:0})],[{},world({vault:"REAUTHORIZATION_REQUIRED"})]]){
    const m=mk(()=>bars(end-144*TF,end));const r=await collectCT({...env,...e,RESEARCH_DB:db(w)},NOW,{vault,session:m.session});
    assert.equal(r,"CT_NOT_DUE");assert.equal(m.calls.length,0);assert.equal(count(w),0);
  }
});
test("first run stores the bounded closed window under the cTrader provider only; an immediate rerun is not due, and a rerun a slot later is idempotent",async()=>{
  const raw=world(),m=mk(op=>bars(op.from,op.to));
  const r=await run(raw,NOW,m);assert.equal(r.status,"ONLINE");assert.equal(count(raw),144);
  assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_candles WHERE provider<>?").get(CT).n,0);
  assert.equal(m.calls[0].to-m.calls[0].from,144*TF);assert.equal(m.calls[0].kind,"history");
  assert.equal(await run(raw,NOW+1,m),"CT_NOT_DUE");assert.equal(m.calls.length,1);   // attempt spacing 300 s
  const before=raw.prepare("SELECT SUM(open+high+low+close) s FROM quorum_candles").get().s;
  const r2=await run(raw,NOW+TF+1,mk(op=>bars(op.from,op.to)));assert.equal(r2.status,"ONLINE");
  assert.equal(count(raw),145);assert.ok(raw.prepare("SELECT SUM(open+high+low+close) s FROM quorum_candles").get().s>before);
  assert.equal(raw.prepare("SELECT failures FROM quorum_provider_gateway WHERE provider=?").get(CT).failures,0);
  assert.equal(raw.prepare("SELECT status FROM quorum_provider_gateway WHERE provider=?").get(CT).status,"CLOSED");
});
test("a hole inside the returned window is refused (nothing written), backs off, and the next healthy window recovers",async()=>{
  const raw=world();
  const bad=await run(raw,NOW,mk(op=>bars(op.from,op.to,[op.from+10*TF])));
  assert.equal(bad.status,"CT_CONTIGUOUS_HISTORY_REQUIRED");assert.equal(count(raw),0);
  const g=raw.prepare("SELECT status,failures,next_probe_at FROM quorum_provider_gateway WHERE provider=?").get(CT);
  assert.equal(g.status,"OPEN");assert.equal(g.failures,1);assert.ok(g.next_probe_at>NOW);
  assert.equal(await run(raw,NOW+60,mk(op=>bars(op.from,op.to))),"CT_NOT_DUE");   // circuit: no probe before next_probe_at
  const ok=await run(raw,g.next_probe_at+TF,mk(op=>bars(op.from,op.to)));
  assert.equal(ok.status,"ONLINE");assert.ok(count(raw)>=144);
  const g2=raw.prepare("SELECT status,failures FROM quorum_provider_gateway WHERE provider=?").get(CT);assert.equal(g2.status,"CLOSED");assert.equal(g2.failures,0);
});
test("a missed interval inside the overlapping window is repaired by the next run (gap repair); revised history is never overwritten",async()=>{
  const raw=world();await run(raw,NOW,mk(op=>bars(op.from,op.to)));
  const t0=NOW+TF+1;                                  // next slot; pretend one earlier bar was never stored
  const hole=end-20*TF;raw.prepare("DELETE FROM quorum_candles WHERE epoch=?").run(hole);assert.equal(count(raw),143);
  const r=await run(raw,t0,mk(op=>bars(op.from,op.to)));assert.equal(r.status,"ONLINE");
  assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_candles WHERE epoch=?").get(hole).n,1);
  // revision: provider now reports different OHLC for stored bars -> refuse, keep the originals
  const orig=raw.prepare("SELECT close FROM quorum_candles WHERE epoch=?").get(end-5*TF).close;
  const rev=await run(raw,t0+2*TF,mk(op=>bars(op.from,op.to,[],0.5)));
  assert.equal(rev.status,"CT_DATA_REVISION_CONFLICT");assert.equal(raw.prepare("SELECT close FROM quorum_candles WHERE epoch=?").get(end-5*TF).close,orig);
});
test("backfill pages walk backwards from the oldest stored bar, only when fresh, only on every sixth slot, (window never older than 7 days is enforced by the guard in collectCT)",async()=>{
  const raw=world(),t=Math.ceil(NOW/(6*TF))*(6*TF)+137;      // slot index divisible by 6
  await run(raw,t-TF,mk(op=>bars(op.from,op.to)));            // seed one slot earlier: newest bar is fresh
  const oldest=()=>raw.prepare("SELECT MIN(epoch) m FROM quorum_candles").get().m;const o0=oldest();
  const m=mk(op=>bars(op.from,op.to));const r=await run(raw,t,m);
  assert.equal(r.status,"CT_HISTORY_PAGE_STORED");assert.equal(m.calls[0].to,o0);assert.equal(m.calls[0].from,o0-144*TF);assert.equal(oldest(),o0-144*TF);
  const raw2=world(),t2=t+TF;await run(raw2,t2-TF,mk(op=>bars(op.from,op.to)));          // slot index not divisible by 6 -> no backfill
  const m2=mk(op=>bars(op.from,op.to));const r2=await run(raw2,t2,m2);assert.notEqual(r2.status,"CT_HISTORY_PAGE_STORED");
});
test("provider errors surface only sanitized CT_ codes and never write candles",async()=>{
  const raw=world();const r=await run(raw,NOW,{session:async()=>{throw Error("token=SECRET-123 leaked")}});
  assert.equal(r.status,"CT_COLLECTION_FAILED");assert.equal(count(raw),0);assert.ok(!JSON.stringify(raw.prepare("SELECT * FROM quorum_provider_gateway").all()).includes("SECRET"));
});
