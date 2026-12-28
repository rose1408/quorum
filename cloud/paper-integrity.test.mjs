// Evidence tests for the paper-test integrity review (Master Directive V2, Batch 4 and section 3A).
// Tests marked CHARACTERISATION record what the active, frozen strategies do today; they are NOT endorsements. Anything that would change
// trading semantics is available only as an opt-in (default off) so the observed strategies keep their exact rules until the owner
// approves a new version.
import test from "node:test";import assert from "node:assert/strict";import {readFileSync} from "node:fs";import {DatabaseSync} from "node:sqlite";
import {evaluateVta,vtaSummary,closedHours,isLive,LIVE} from "./vta-runner.mjs";
import {fvgStep} from "./vta.mjs";

function d1(raw){const stmt=(sql,p=[])=>({bind:(...q)=>stmt(sql,q),first:async()=>raw.prepare(sql).get(...p)??null,
  all:async()=>({results:raw.prepare(sql).all(...p)}),run:async()=>raw.prepare(sql).run(...p),_exec:()=>raw.prepare(sql).run(...p)});
  return {prepare:sql=>stmt(sql),batch:async list=>{raw.exec("BEGIN");try{for(const s of list)s._exec();raw.exec("COMMIT");}catch(e){raw.exec("ROLLBACK");throw e;}return list.map(()=>({success:true}));}};}
function world(){const raw=new DatabaseSync(":memory:");
  raw.exec("CREATE TABLE quorum_candles(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,epoch INTEGER,open REAL,high REAL,low REAL,close REAL,PRIMARY KEY(symbol,provider,timeframe_seconds,epoch))");
  raw.exec(readFileSync(new URL("./vta-schema.sql",import.meta.url),"utf8"));return raw;}
const q=(ts,c)=>({ts,open:c,high:c,low:c,close:c});

// ---- risk 2: closedHours (H1 from M15) --------------------------------------------------------------------------------------------------
test("CHARACTERISATION closedHours: a later hour closes an earlier hour even when quarters are missing",()=>{
  assert.deepEqual(closedHours([q(0,1),q(1800,2),q(3600,3)]),[{ts:0,close:2}]);   // quarters :15 and :45 missing, hour still returned
});
test("closedHours opt-in requireComplete refuses an hour with missing quarters; default behaviour is unchanged",()=>{
  assert.deepEqual(closedHours([q(0,1),q(1800,2),q(3600,3)],{requireComplete:true}),[]);
  const full=[q(0,1),q(900,2),q(1800,3),q(2700,4),q(3600,5)];
  assert.deepEqual(closedHours(full,{requireComplete:true}),closedHours(full));
});

// ---- risk 3: isLive has no lower bound --------------------------------------------------------------------------------------------------
test("isLive rejects a candle that has not closed yet (negative age) and keeps the existing upper bound",()=>{
  const c={ts:1000};
  assert.equal(isLive(c,300,1300),true);                    // just closed
  assert.equal(isLive(c,300,1300+LIVE[300]),true);          // oldest accepted
  assert.equal(isLive(c,300,1300+LIVE[300]+1),false);       // too old (unchanged)
  assert.equal(isLive(c,300,1299),false);                   // still forming: previously accepted
  assert.equal(isLive(c,300,0),false);                      // candle from the future
});

// ---- risks 1 and 4: FVG hour aggregation ------------------------------------------------------------------------------------------------
function hourOf12(t0,a,b){const o=[];for(let i=0;i<12;i++){const x=a+(b-a)*i/12,y=a+(b-a)*(i+1)/12;o.push({ts:t0+i*300,open:x,high:Math.max(x,y)+0.1,low:Math.min(x,y)-0.1,close:y});}return o;}
const T0=Date.UTC(2026,11,1,0)/1000;
test("CHARACTERISATION fvgStep: an hour holding only 2 of 12 M5 candles is finalised when the next hour starts",()=>{
  const sparse=hourOf12(T0+3600,100,110).slice(0,2);                           // only the first two candles of the middle hour were stored
  const {state}=fvgStep(null,[...hourOf12(T0,100,100.05),...sparse,...hourOf12(T0+7200,110,112),...hourOf12(T0+10800,112,112.5).slice(0,1)]);
  assert.equal(state.hours.length>=3,true,"incomplete hour was accepted as a closed H1 bar");
});
test("fvgStep opt-in requireFullHours refuses to build zones from an incomplete hour; default is unchanged",()=>{
  const sparse=hourOf12(T0+3600,100,110).slice(0,2);
  const feed=[...hourOf12(T0,100,100.05),...sparse,...hourOf12(T0+7200,110,112),...hourOf12(T0+10800,112,112.5).slice(0,1)];
  const strict=fvgStep(null,feed,{requireFullHours:true}).state;
  assert.equal(strict.zones.length,0);
  const full=[...hourOf12(T0,100,100.05),...hourOf12(T0+3600,100,110),...hourOf12(T0+7200,110,112),...hourOf12(T0+10800,112,112.5).slice(0,1)];
  assert.deepEqual(fvgStep(null,full,{requireFullHours:true}),fvgStep(null,full),"complete data gives identical state and signals either way");
});

// ---- risk 10: lifetime statistics -------------------------------------------------------------------------------------------------------
test("vtaSummary lifetime totals and open positions are not limited to the latest 600 trades",async()=>{
  const raw=world(),db=d1(raw);
  const ins=raw.prepare("INSERT INTO quorum_vta_trades(rule,entry_epoch,side,entry,stop,target,risk,cost,risk_usd,fits_cap,capped_from,bars,status,exit_epoch,exit_price,r,pnl_usd,checked_epoch,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)");
  ins.run("vta_hypershot",1,1,100,99,102,1,0.25,1,1,null,1,"OPEN",null,null,0,0,1,1,1);                       // an OLD open position
  for(let i=0;i<700;i++)ins.run("vta_momentum_stall",1000+i,1,100,99,102,1,0.25,1,1,null,1,"CLOSED",1100+i,101,i%2?1:-1,i%2?1:-1,1,1,1);
  const s=await vtaSummary(db);
  const stall=s.find(x=>x.rule==="vta_momentum_stall"),hyper=s.find(x=>x.rule==="vta_hypershot");
  assert.equal(stall.all.trades,700,"lifetime count must cover every closed trade");
  assert.equal(stall.all.wins,350);
  assert.equal(hyper.open?.entry_epoch,1,"an old open position must still be shown");
  assert.equal(stall.recent.length,5);
});

// ---- risk 11: failures are durable and visible ------------------------------------------------------------------------------------------
test("an evaluation failure is stored durably, shown in the summary and cleared by the next success",async()=>{
  const raw=world(),db=d1(raw);
  raw.exec("ALTER TABLE quorum_candles RENAME TO quorum_candles_x");                // simulate a broken read path
  const warn=console.warn;console.warn=()=>{};
  try{await evaluateVta(db,1_800_000_000);}finally{console.warn=warn;}
  let s=await vtaSummary(db);
  assert.ok(s.every(r=>r.evaluationError&&r.evaluationError.at===1_800_000_000),"every rule reports the failed evaluation");
  raw.exec("ALTER TABLE quorum_candles_x RENAME TO quorum_candles");
  await evaluateVta(db,1_800_000_600);
  s=await vtaSummary(db);
  assert.ok(s.every(r=>!r.evaluationError),"cleared after a successful evaluation");
});

// ---- risks 7, 8, 9: US30 research definitions (CHARACTERISATION ONLY; the observed rules are not changed) ---------------------------------
import {evaluateOvernight,evaluateStretch,nyAt,STRETCH} from "./vta-runner.mjs";
const US=(raw,tf,ep,c)=>raw.prepare("INSERT OR REPLACE INTO quorum_candles VALUES ('US30','BIQUOTE_AGGREGATE',?,?,?,?,?,?)").run(tf,ep,c,c,c,c);
const stateOf=(raw,k)=>{const r=raw.prepare("SELECT json FROM quorum_vta_state WHERE key=?").get(k);return r?JSON.parse(r.json):null;};
const dayEndOf=k=>(k+1)*86400-7200;

test("CHARACTERISATION stretch fade: a futures day with only two stored candles 8 hours apart counts as a qualified day",async()=>{
  const raw=world(),db=d1(raw),done=Math.floor((1_790_000_000-300+7200)/86400)-1;
  for(let k=done-30;k<=done;k++){const e=dayEndOf(k-1);US(raw,300,e,100+k%7);US(raw,300,e+8*3600,100+k%5);}   // 2 candles per day instead of 100+
  await evaluateStretch(db,dayEndOf(done)+400);
  const days=stateOf(raw,"stretch").days;
  assert.ok(days.length>=20,"sparse days were accepted: day qualification does not prove candle count or coverage ("+days.length+" accepted)");
});

test("CHARACTERISATION stretch fade: a day whose candles arrive late is skipped permanently (the checkpoint advances without it)",async()=>{
  const raw=world(),db=d1(raw),now0=1_790_000_000,done=Math.floor((now0-300+7200)/86400)-1;
  const fill=(k)=>{const e=dayEndOf(k-1);for(let i=0;i<=100;i++)US(raw,300,e+i*300+ (i===100?7*3600:0),100+k%9);};
  for(let k=done-30;k<done;k++)fill(k);                          // every earlier day present, the newest day not yet stored
  await evaluateStretch(db,dayEndOf(done)+400);
  assert.equal(stateOf(raw,"stretch").lastK,done);
  const before=stateOf(raw,"stretch").days.length;
  fill(done);                                                      // the collector catches up later
  assert.equal(await evaluateStretch(db,dayEndOf(done)+4000),"UNCHANGED");
  assert.equal(stateOf(raw,"stretch").days.length,before,"the late day is never added; the 20-day window silently excludes it");
});

test("CHARACTERISATION overnight: a late substitute candle books the exit as EXIT_0930 although it is not 09:30",async()=>{
  const raw=world(),db=d1(raw),mon=nyAt(Date.UTC(2026,11,7)/1000,15,55),due=nyAt(Date.UTC(2026,11,8)/1000,9,30);
  raw.prepare("INSERT INTO quorum_vta_trades(rule,entry_epoch,side,entry,stop,target,risk,cost,risk_usd,fits_cap,capped_from,bars,status,exit_epoch,exit_price,r,pnl_usd,checked_epoch,created_at,updated_at) VALUES ('us30_overnight',?,1,100,0,0,1,3,0,1,null,0,'OPEN',null,null,0,null,?,1,1)").run(mon,mon);
  US(raw,300,due+5*3600,110);                                      // first stored candle is 5 hours after the scheduled exit
  await evaluateOvernight(db,due+5*3600+400);
  const t=raw.prepare("SELECT status,exit_epoch FROM quorum_vta_trades WHERE rule='us30_overnight'").get();
  assert.equal(t.status,"EXIT_0930");
  assert.equal(t.exit_epoch,due+5*3600,"exit booked 5 hours late with no distinction from an exact 09:30 exit");
});

// ---- Batch 4 continuation: replay limit, unknown price paths, duplicates, fingerprints ----------------------------------------------------
import {createHash} from "node:crypto";
import {VTA_TESTS,asiaSignals,stallSignals,hypershotSignals,fvgStep as fvg0,openTrade,stepTrade,timeExitDue,runPaper,h1TrendStep} from "./vta.mjs";
const GOLD=(raw,tf,ep,o,h,l,c)=>raw.prepare("INSERT OR REPLACE INTO quorum_candles VALUES ('XAUUSD','BIQUOTE_AGGREGATE',?,?,?,?,?,?)").run(tf,ep,o,h,l,c);
const openGold=(raw,rule,entryEpoch,checked)=>raw.prepare("INSERT INTO quorum_vta_trades(rule,entry_epoch,side,entry,stop,target,risk,cost,risk_usd,fits_cap,capped_from,bars,status,exit_epoch,exit_price,r,pnl_usd,checked_epoch,created_at,updated_at) VALUES (?,?,1,2000,1990,2030,10,0.25,10,1,null,0,'OPEN',null,null,0,0,?,1,1)").run(rule,entryEpoch,checked);
const seedTrend=(raw,now)=>raw.prepare("INSERT INTO quorum_vta_state(key,json,updated_at) VALUES ('trend',?,1)").run(JSON.stringify({n:300,ef:2000,es:2000,lastOpen:Math.floor(now/3600)*3600,recent:[[Math.floor(now/3600)*3600,1]]}));
const flagOf=(raw,rule)=>{const r=raw.prepare("SELECT json FROM quorum_vta_state WHERE key=?").get("integrity:"+rule);return r?JSON.parse(r.json):null;};

test("an open trade replayed across a gap longer than 3000 candles is flagged and cannot qualify for promotion",async()=>{
  const raw=world(),db=d1(raw),now=1_790_000_000-1_790_000_000%300,t0=now-3700*300;
  openGold(raw,"vta_momentum_stall",t0,t0);seedTrend(raw,now+300);
  for(let i=1;i<=3600;i++)GOLD(raw,300,t0+i*300,2000,2001,1999,2000);
  const warn=console.warn;console.warn=()=>{};try{await evaluateVta(db,t0+3601*300+60);}finally{console.warn=warn;}
  assert.equal(flagOf(raw,"vta_momentum_stall")?.kind,"REPLAY_TRUNCATED");
  const s=(await vtaSummary(db)).find(x=>x.rule==="vta_momentum_stall");
  assert.equal(s.qualifiesForPromotion,false);assert.equal(s.integrity.kind,"REPLAY_TRUNCATED");
});
test("a missing-candle stretch while a trade is open is flagged; the trade's own numbers are not rewritten",async()=>{
  const raw=world(),db=d1(raw),base=1_790_000_000-1_790_000_000%300-400*300;
  openGold(raw,"vta_hypershot",base,base);seedTrend(raw,base+400*300);
  for(let i=1;i<=10;i++)GOLD(raw,300,base+i*300,2000,2001,1999,2000);
  for(let i=70;i<=399;i++)GOLD(raw,300,base+i*300,2000,2001,1999,2000);           // candles 11-69 (about 5 h) missing
  const warn=console.warn;console.warn=()=>{};try{await evaluateVta(db,base+400*300+60);}finally{console.warn=warn;}
  assert.equal(flagOf(raw,"vta_hypershot")?.kind,"MISSING_CANDLES_WHILE_OPEN");
  assert.equal(raw.prepare("SELECT entry,stop FROM quorum_vta_trades WHERE rule='vta_hypershot'").get().entry,2000);
});
test("running the same evaluation twice, or two at once, never duplicates a position",async()=>{
  const raw=world(),db=d1(raw);
  for(const rule of ["vta_asia_breakout"])openGold(raw,rule,1_700_000_000,1_700_000_000);
  const warn=console.warn;console.warn=()=>{};
  try{await Promise.all([evaluateVta(db,1_790_000_000),evaluateVta(db,1_790_000_000)]);await evaluateVta(db,1_790_000_000);}finally{console.warn=warn;}
  assert.equal(raw.prepare("SELECT COUNT(*) AS n FROM quorum_vta_trades WHERE status='OPEN' AND rule='vta_asia_breakout'").get().n,1);
  assert.throws(()=>openGold(raw,"vta_asia_breakout",1_700_000_000,1),"the (rule, entry) key is unique, so a duplicate insert is impossible");
});

// Frozen-semantics fingerprints: if any observed strategy's code or parameters change, this fails and forces an explicit new version.
// To change a strategy: create a new versioned rule, record it in docs/SEMANTIC_CHANGE_REGISTER.md, then update the hash in the same reviewed PR.
const sha=x=>createHash("sha256").update(typeof x==="string"?x:JSON.stringify(x)).digest("hex").slice(0,16);
const params=Object.fromEntries(Object.entries(VTA_TESTS).map(([k,v])=>{const {backtest,label,...rest}=v;return [k,rest];}));
test("fingerprints of the six observed strategies (frozen semantics) – print current values when they change",()=>{
  const cur={asia:sha(asiaSignals.toString()),stall:sha(stallSignals.toString()),hyper:sha(hypershotSignals.toString()),fvg:sha(fvg0.toString().replace(/\s+/g," ")),
    trade:sha(openTrade.toString()+stepTrade.toString()+timeExitDue.toString()),params:sha(params)};
  assert.deepEqual(cur,EXPECTED);
});
const EXPECTED={"asia":"0fa5c20cad668184","stall":"0f04424d1fa6ca27","hyper":"d89e7ae55a53b5a7","fvg":"8a58c81ae82fb1ac","trade":"b7fb5a823fc9257e","params":"341967937967984d"};   // fvg hash includes the opt-in requireFullHours code (default off)

// ---- Batch 12: corrupted research state ------------------------------------------------------------------------------------------------
test("corrupted stored state never crashes an evaluation and never books a back-filled trade",async()=>{
  const raw=world(),db=d1(raw),now=1_790_000_000-1_790_000_000%300;
  for(let i=0;i<400;i++)GOLD(raw,300,now-(400-i)*300,2000,2000.5,1999.5,2000+(i%3)*0.1);
  for(const k of ["trend","m5","fvg","stretch","asia"])raw.prepare("INSERT INTO quorum_vta_state(key,json,updated_at) VALUES (?,?,1)").run(k,"not json{{");
  const warn=console.warn;console.warn=()=>{};let res;try{res=await evaluateVta(db,now+120);}finally{console.warn=warn;}
  assert.ok(res.every(r=>r[1]!=="ERROR"),JSON.stringify(res));
  assert.equal(raw.prepare("SELECT COUNT(*) AS n FROM quorum_vta_trades").get().n,0);
});

// True interleaving: run A reads an OPEN position, run B (newer) closes it, then A's stale write lands. A closed trade must never be reopened.
test("a stale concurrent evaluation cannot reopen a trade that a newer evaluation already closed",async()=>{
  const raw=world(),base=1_790_000_000-1_790_000_000%300-60*300;
  openGold(raw,"vta_hypershot",base,base);seedTrend(raw,base+60*300);
  for(let i=-320;i<=20;i++)GOLD(raw,300,base+i*300,2000,2001,1999,2000);
  let gate,release=new Promise(r=>gate=r),blocked,blockedP=new Promise(r=>blocked=r),first=true;
  const dbA=(()=>{const inner=d1(raw);return {prepare:inner.prepare,batch:async list=>{if(first){first=false;blocked();await release;}return inner.batch(list);}};})();
  const warn=console.warn;console.warn=()=>{};
  try{
    const A=evaluateVta(dbA,base+21*300+30);
    await blockedP;                                                                         // A has read its candles and holds a stale view
    for(let i=21;i<=25;i++)GOLD(raw,300,base+i*300,2000,2040,1999,2035);                    // the target is now hit
    await evaluateVta(d1(raw),base+26*300+30);                                              // B (newer) closes it
    const closed=raw.prepare("SELECT status,exit_epoch FROM quorum_vta_trades WHERE rule='vta_hypershot' AND entry_epoch=?").get(base);
    assert.notEqual(closed.status,"OPEN","precondition: the newer run closed the trade");
    gate();await A;
  }finally{console.warn=warn;}
  const after=raw.prepare("SELECT status,exit_epoch FROM quorum_vta_trades WHERE rule='vta_hypershot' AND entry_epoch=?").get(base);
  assert.notEqual(after.status,"OPEN","a closed position must stay closed");
  assert.equal(raw.prepare("SELECT COUNT(*) AS n FROM quorum_vta_trades WHERE rule='vta_hypershot' AND entry_epoch=?").get(base).n,1);
});

test("CHARACTERISATION theoretical fill: a paper trade enters at the CLOSE of its signal candle, a price that cannot be observed at that moment",()=>{
  const c={ts:1_790_000_000,open:2000,high:2010,low:1995,close:2004};
  const t=openTrade("vta_hypershot",c,{side:1,stop:1994,risk:10});
  assert.equal(t.entry,2004,"entry is the signal candle close, not the next candle's open");
  assert.equal(t.entry_epoch,c.ts,"and it is stamped with the signal candle's own open time");
  assert.equal(t.target,2004+3*10);
  assert.ok(t.cost>0,"a fixed cost is charged, but no slippage versus the first observable price is modelled");
});
test("the four gold tests' rule identity is a stable key (the two US30 tests are pinned in us30-stretch/overnight tests): a versioned challenger would need a new rule name, never an edit of an existing one",()=>{
  assert.deepEqual(Object.keys(VTA_TESTS).sort(),["vta_asia_breakout","vta_fvg_choch","vta_hypershot","vta_momentum_stall"]);
});
