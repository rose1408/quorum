import test from "node:test";import assert from "node:assert/strict";import {DatabaseSync} from "node:sqlite";
import {appData,appRoute,APP_PAGE,REASONS} from "./app.mjs";
function d1(raw){return {prepare(sql){return {bind:(...p)=>({all:async()=>({results:raw.prepare(sql).all(...p)}),first:async()=>raw.prepare(sql).get(...p)??null}),all:async()=>({results:raw.prepare(sql).all()})};}};}
function world(){const raw=new DatabaseSync(":memory:");raw.exec(`
 CREATE TABLE quorum_markets(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,enabled INTEGER);
 CREATE TABLE quorum_collectors(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,status TEXT,last_candle_epoch INTEGER,last_attempt_at INTEGER,last_success_at INTEGER,failure_count INTEGER);
 CREATE TABLE quorum_provider_gateway(provider TEXT,status TEXT,reason TEXT,failures INTEGER,next_probe_at INTEGER,updated_at INTEGER);
 CREATE TABLE lab_jobs(kind TEXT,status TEXT,updated_at INTEGER,result_json TEXT,idem_key TEXT);
 CREATE TABLE quorum_system_events(severity TEXT,event_type TEXT,created_at INTEGER);
 CREATE TABLE quorum_workers(worker_id TEXT,status TEXT,heartbeat_at INTEGER);
 CREATE TABLE quorum_ct_vault(id INTEGER,status TEXT,updated_at INTEGER,cipher TEXT);
 CREATE TABLE rl_rejections(reason TEXT);`);return raw;}
test("appData returns lean, secret-free production summaries and compacts research rounds",async()=>{
  const raw=world();raw.exec(`INSERT INTO quorum_markets VALUES('STEP_INDEX','DERIV_CTRADER_DEMO',300,1),('XAUUSD','BIQUOTE_AGGREGATE',300,0);
   INSERT INTO quorum_collectors VALUES('STEP_INDEX','DERIV_CTRADER_DEMO',300,'ONLINE',1000,1000,1000,0);
   INSERT INTO quorum_ct_vault VALUES(1,'VIEW_ONLY_DEMO_VERIFIED',5,'SECRET-CIPHER-TEXT');
   INSERT INTO lab_jobs VALUES('DISCOVERY_ROUND','DONE',50,'{"status":"REJECTED","reason":"NEIGHBOUR_FRAGILE","candidates_tested":20,"instrument":"STEP_INDEX","provider":"CTRADER_DERIV_DEMO_NATIVE"}','k');
   INSERT INTO rl_rejections VALUES('TOO_FEW_TRAIN_TRADES'),('TOO_FEW_TRAIN_TRADES');`);
  const a=await appData(d1(raw),100,{level:"NORMAL"});
  assert.equal(a.streams.length,1);assert.equal(a.streams[0].provider,"DERIV_CTRADER_DEMO");   // only the enabled row: nothing else is activated
  assert.equal(a.rounds[0].reason,"NEIGHBOUR_FRAGILE");assert.equal(a.rounds[0].candidates,20);
  assert.equal(a.rejections[0].n,2);assert.equal(a.ctrader.status,"VIEW_ONLY_DEMO_VERIFIED");
  assert.equal(a.orders,"DISABLED");assert.ok(!JSON.stringify(a).includes("SECRET-CIPHER-TEXT"));
});
test("a failed query becomes null (shown as unavailable), never a guess",async()=>{
  const raw=new DatabaseSync(":memory:");const a=await appData(d1(raw),100,null);
  assert.equal(a.streams,null);assert.equal(a.rounds,null);
});
test("route: owner authentication comes before any content; page is CSP-locked; other paths fall through",async()=>{
  const deny=async()=>false,allow=async()=>true,req=p=>new Request("https://x"+p);
  assert.equal((await appRoute(req("/app"),{},{}, {authorizeOwner:deny})).status,403);
  assert.equal((await appRoute(req("/api/app/summary"),{},{}, {authorizeOwner:deny})).status,403);
  const ok=await appRoute(req("/app"),{},{}, {authorizeOwner:allow});
  assert.equal(ok.status,200);assert.match(ok.headers.get("Content-Security-Policy"),/form-action 'none'/);assert.match(ok.headers.get("Content-Security-Policy"),/default-src 'none'/);
  assert.equal(ok.headers.get("Cache-Control"),"no-store");
  assert.equal(await appRoute(req("/dashboard"),{},{}, {authorizeOwner:allow}),null);
  assert.equal((await appRoute(new Request("https://x/app",{method:"POST"}),{},{}, {authorizeOwner:allow})).status,405);
});
test("page: six tabs, compiles, uses textContent rendering and the CSP-compatible fetch-based OAuth start",()=>{
  for(const t of ["Overview","Markets","Discovery","Strategy Lab","Reports","System"])assert.ok(APP_PAGE.includes('"'+t+'"'),t);
  const m=APP_PAGE.match(/<script>([\s\S]*)<\/script>/);assert.ok(m);new Function(m[1]);
  assert.ok(!/\.innerHTML\s*=/.test(m[1]));assert.ok(!/<form|window\.open|eval\(/.test(APP_PAGE));
  assert.ok(m[1].includes('"X-Quorum-CT-Start":"1"')&&m[1].includes("redirect:\"error\""));
  assert.ok(m[1].includes("document.hidden"));   // no background polling while hidden
  assert.ok(m[1].includes("Stored candles are every candle")&&m[1].includes("qualified"));
});
test("every rejection code seen in production has a plain-language explanation",()=>{
  for(const c of ["TOO_FEW_TRAIN_TRADES","TRAIN_NOT_PROFITABLE","TRAIN_PROFIT_FACTOR_LOW","NEIGHBOUR_FRAGILE","NOT_SELECTED_IN_ROUND","HOLDOUT_NOT_POSITIVE","FAILS_TWO_PIP_SPREAD","FAILS_ADVERSE_SLIPPAGE","NOT_BETTER_THAN_RANDOM_ENTRY","NOT_BETTER_THAN_STOP_AWARE_RANDOM_ENTRY","UNRESOLVED_DEFECTS_AND_TAIL_TOO_SHORT","NO_DATA","AWAITING_FRESH_HOLDOUT","INSTRUMENT_METADATA_REQUIRED"])assert.ok(REASONS[c],c);
});

test("batch 1: consolidated functions are present, lazy, and use the existing protocols", async()=>{
  const {APP_PAGE}=await import("./app.mjs");
  for(const needle of ["/api/research?symbol=","/api/advisory/explain?q=","/api/lab/file/start","/api/lab/file/chunk","/api/lab/file/finish","/api/lab/files","crypto.subtle.digest","DERIV_CTRADER_DEMO","chartPanel","evidencePanel","importerCard","advisoryCard","newsCard","shadowSections","rel=\"icon\""])
    assert.ok(APP_PAGE.includes(needle),"missing "+needle);
  assert.ok(!/\.innerHTML\s*=|insertAdjacentHTML|document\.write/.test(APP_PAGE),"no HTML injection sinks");
  // the chart is drawn from stored candles only and marks gaps instead of inventing candles
  assert.ok(APP_PAGE.includes("gapline"));
  const sc=APP_PAGE.match(/<script>([\s\S]*)<\/script>/)[1];new Function(sc);
});
test("batch 3: classic dashboard no longer hard-codes native collection as DISABLED", async()=>{
  const w=(await import("node:fs")).readFileSync(new URL("./worker.mjs",import.meta.url),"utf8");
  assert.ok(!w.includes("['Collection','DISABLED']"));
  assert.ok(w.includes("Native collection")&&w.includes("ctPaint"));
  assert.ok(!w.includes("collection stays disabled until"));
});

test("native stored count is bounded, cached, and dead jobs are reported without being altered",async()=>{
  const raw=new DatabaseSync(":memory:");raw.exec(`
   CREATE TABLE quorum_markets(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,enabled INTEGER);
   CREATE TABLE quorum_collectors(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,status TEXT,last_candle_epoch INTEGER,last_attempt_at INTEGER,last_success_at INTEGER,failure_count INTEGER);
   CREATE TABLE quorum_candles(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,epoch INTEGER);
   CREATE TABLE lab_jobs(job_id TEXT,kind TEXT,status TEXT,attempts INTEGER,updated_at INTEGER,result_json TEXT,idem_key TEXT,error TEXT,params_json TEXT);
   INSERT INTO quorum_markets VALUES('STEP_INDEX','DERIV_CTRADER_DEMO',300,1),('STEP_INDEX','DERIV_PUBLIC',300,1);
   INSERT INTO quorum_collectors VALUES('STEP_INDEX','DERIV_CTRADER_DEMO',300,'ONLINE',1000,1000,1000,0),('STEP_INDEX','DERIV_PUBLIC',300,'ONLINE',1000,1000,1000,0);
   INSERT INTO lab_jobs VALUES('j1','RESEARCH_ROUND','DEAD',3,50,NULL,'k','PineUnsupported: strategy slippage is expressed in ticks: supply instrument metadata (mintick)','{"symbol":"XAUUSD","provider":"BIQUOTE_AGGREGATE","tf":300}');`);
  for(let i=0;i<7;i++)raw.prepare("INSERT INTO quorum_candles VALUES('STEP_INDEX','DERIV_CTRADER_DEMO',300,?)").run(i*300);
  for(let i=0;i<9;i++)raw.prepare("INSERT INTO quorum_candles VALUES('STEP_INDEX','DERIV_PUBLIC',300,?)").run(i*300);
  const sqls=[];const db={prepare(sql){sqls.push(sql);return {bind:(...p)=>({all:async()=>({results:raw.prepare(sql).all(...p)})})};}};
  const a=await appData(db,2000);
  const nat=a.streams.find(s=>s.provider==="DERIV_CTRADER_DEMO"),pub=a.streams.find(s=>s.provider==="DERIV_PUBLIC");
  assert.equal(nat.stored.n,7);assert.equal(nat.stored.capped,false);assert.equal(pub.stored,undefined,"assessed public streams are never counted here");
  assert.ok(sqls.some(x=>/LIMIT \?\)/.test(x)),"count is bounded");
  const before=sqls.filter(x=>/COUNT\(epoch\) AS n,MIN/.test(x)).length;await appData(db,2100);
  assert.equal(sqls.filter(x=>/COUNT\(epoch\) AS n,MIN/.test(x)).length,before,"cached for 15 minutes");
  assert.equal(a.deadJobs.length,1);assert.match(a.deadJobs[0].note,/instrument details/);assert.match(a.deadJobs[0].action,/obsolete/);
  assert.ok(!sqls.some(x=>/^\s*(UPDATE|DELETE|INSERT)/i.test(x)),"read only");
  assert.equal(raw.prepare("SELECT status FROM lab_jobs").get().status,"DEAD");
});
test("page adds assessment state, scroll handling and stacked mobile tables",async()=>{
  const {APP_PAGE}=await import("./app.mjs");
  for(const n of ["Assessment pending","Last assessed","window.scrollTo(0,0)","cardwrap","data-label","Historical failures (kept as evidence)"])assert.ok(APP_PAGE.includes(n),n);
});

test("governance availability is reported by the summary: not initialised without the tables, enforcing with them",async()=>{
  const raw=world();const a=await appData(d1(raw),1000);
  assert.equal(a.governance.mode,"NOT_INITIALISED");
  raw.exec("CREATE TABLE rl_identity(seq INTEGER PRIMARY KEY,artifact_id TEXT)");
  assert.equal((await appData(d1(raw),1000)).governance.mode,"ENFORCING");
  assert.match(APP_PAGE,/governance migration/);assert.match(APP_PAGE,/multiple-testing policy qp-3/);assert.match(APP_PAGE,/Shared lineage/);
});

test("System tab has a research-governance section and it is part of the page",()=>{
  assert.match(APP_PAGE,/"Research governance"/);assert.match(APP_PAGE,/Shared hypothesis registry/);
});

test("a degraded summary lists what is unavailable and is never cached as if it were a real answer",async()=>{
  const raw=world();raw.exec("ALTER TABLE lab_jobs ADD COLUMN attempts INTEGER");raw.exec("ALTER TABLE lab_jobs ADD COLUMN error TEXT");raw.exec("ALTER TABLE lab_jobs ADD COLUMN params_json TEXT");raw.exec("INSERT INTO lab_jobs(kind,status,updated_at,result_json,idem_key) VALUES('DISCOVERY_ROUND','DONE',50,'{}','k')");
  const base=d1(raw);
  const broken={prepare:sql=>/FROM lab_jobs/.test(sql)?{bind:()=>({all:async()=>{throw new Error("D1_ERROR");},first:async()=>{throw new Error("D1_ERROR");}})}:base.prepare(sql)};
  const a=await appData(broken,100,null);
  assert.equal(a.jobs,null);assert.ok(a.unavailable.includes("jobs"));
  // route: first call degraded (not cached), second call on a healthy database returns a real, complete answer
  let db=broken;const env={get RESEARCH_DB(){return db;}};
  const ask=async()=>appRoute(new Request("https://q.test/api/app/summary"),env,{},{authorizeOwner:async()=>true,now:()=>5_000_000});
  const r1=await (await ask()).json();assert.ok(r1.unavailable.includes("jobs"));
  db=base;const r2=await (await ask()).json();assert.deepEqual(r2.unavailable,[]);assert.ok(Array.isArray(r2.jobs));
  const r3=await (await ask()).json();assert.deepEqual(r3.unavailable,[]);       // the healthy answer IS cached
});
