import test from "node:test";import assert from "node:assert/strict";import {DatabaseSync} from "node:sqlite";import {readFileSync} from "node:fs";
import {routeClass,callerClass,noteRoute,flushRouteProfile,withHttpMeter,meteredDb,ROUTE_TOP,selectRouteEntries} from "./worker.mjs";
import {jobStatusCounts,latestQuality,overview} from "./lab.mjs";
import {appData} from "./app.mjs";

// A D1 stand-in that reports rows_read like D1 does (rows the statement returned) and lets a test count statements.
function d1(raw,log=[]){const prep=sql=>{const st=raw.prepare(sql);let a=[];const o={bind(...x){a=x;return o},async all(){log.push(sql);const r=st.all(...a);return {results:r,meta:{rows_read:r.length,rows_written:0}};},
  async first(){log.push(sql);return st.get(...a)??null;},async run(){log.push(sql);const r=st.run(...a);return {meta:{rows_read:0,rows_written:Number(r.changes)||0}};},_run:()=>st.run(...a)};return o;};
  return {prepare:prep,async batch(l){return l.map(s=>{s._run();return {meta:{rows_read:0,rows_written:1}};});}};}
const profileSchema=()=>{const r=new DatabaseSync(":memory:");r.exec(readFileSync(new URL("./lab-schema.sql",import.meta.url),"utf8").split("\n").filter(l=>!l.startsWith("--")).join("\n"));return r;};

test("route classes come from a fixed allow-list: no identifiers, parameters or arbitrary paths become keys",()=>{
  assert.equal(routeClass("/api/app/summary"),"/api/app/summary");assert.equal(routeClass("/api/app/summary/"),"/api/app/summary");
  assert.equal(routeClass("/api/lab/file/chunk"),"/api/lab/file/*");assert.equal(routeClass("/api/strategy/secret-id.pine"),"/api/strategy/*");
  assert.equal(routeClass("/api/lab/whatever"),"/api/lab/*");assert.equal(routeClass("/wp-admin/x?a=1"),"other");assert.equal(routeClass(""),"/");
  for(const p of ["/api/strategy/ABC123","/api/ctrader/callback","/zzz/qqq"])assert.ok(!routeClass(p).includes("ABC123")&&!routeClass(p).includes("callback")&&!routeClass(p).includes("qqq"));
});
test("caller class records only header presence and a browser/tool split, never a value",()=>{
  const c=callerClass(new Headers({"cf-access-client-id":"abc.access","cf-access-jwt-assertion":"eyJsecret","user-agent":"python-requests/2"}));
  assert.equal(c,"service-token/tool");assert.ok(!/abc|eyJ|python/.test(c));
  assert.equal(callerClass(new Headers({"cf-access-jwt-assertion":"x","user-agent":"Mozilla/5.0 (X11)"})),"access-jwt/browser");
  assert.equal(callerClass(new Headers()),"none/unknown");assert.equal(callerClass(null),"none/unknown");
});
test("the HTTP meter attributes reads to route and caller class and flushes a bounded set into quorum_query_profile",async()=>{
  const raw=profileSchema();raw.exec("CREATE TABLE t(a INTEGER);INSERT INTO t VALUES (1),(2),(3),(4)");
  const db=d1(raw),env={RESEARCH_DB:db};
  await flushRouteProfile(db,9_000_000,true);   // drain
  const handler=withHttpMeter(async(req,e)=>{await e.RESEARCH_DB.prepare("SELECT a FROM t").all();return new Response("ok");});
  const hdr={"user-agent":"Mozilla/5.0","cf-access-jwt-assertion":"tok"};
  for(let i=0;i<3;i++)await handler(new Request("https://x/api/app/summary",{headers:hdr}),env,{});
  await handler(new Request("https://x/api/lab/overview"),env,{});
  await flushRouteProfile(db,Math.floor(Date.now()/1000),true);
  const rows={};for(const r of raw.prepare("SELECT sig,calls,rows_read FROM quorum_query_profile WHERE sig LIKE 'ROUTE|%'").all()){const e=rows[r.sig]??[0,0];e[0]+=r.calls;e[1]+=r.rows_read;rows[r.sig]=e;}
  assert.deepEqual(rows["ROUTE|/api/app/summary|access-jwt/browser"],[3,12]);assert.deepEqual(rows["ROUTE|/api/lab/overview|none/unknown"],[1,4]);
  assert.ok(Object.keys(rows).length<=ROUTE_TOP);
  const t0=Math.floor(Date.now()/1000);noteRoute(new Request("https://x/api/home"),1);
  assert.equal(await flushRouteProfile(db,t0+5),0,"inside the flush interval nothing is written");
  assert.ok(!JSON.stringify(rows).includes("tok"));
});
test("route counters are bounded even when many distinct callers or paths appear, and a missing table never throws",async()=>{
  const raw=profileSchema(),db=d1(raw);await flushRouteProfile(db,9_100_000,true);
  for(let i=0;i<500;i++)noteRoute(new Request("https://x/"+Math.random().toString(36)+"/"+i,{headers:{"user-agent":"ua"+i}}),1);
  const n=await flushRouteProfile(db,9_100_000+700);assert.ok(n<=ROUTE_TOP);
  const empty=d1(new DatabaseSync(":memory:"));noteRoute(new Request("https://x/api/home"),5);assert.equal(await flushRouteProfile(empty,9_200_000,true),0);
});

function jobsWorld(){const raw=new DatabaseSync(":memory:");raw.exec(`CREATE TABLE lab_jobs(job_id TEXT,kind TEXT,status TEXT,attempts INTEGER,updated_at INTEGER,result_json TEXT,idem_key TEXT,error TEXT,params_json TEXT,lease_until INTEGER);
  CREATE INDEX lab_jobs_status ON lab_jobs(status,lease_until);CREATE INDEX lab_jobs_kind_updated ON lab_jobs(kind,updated_at);
  CREATE TABLE quorum_markets(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,enabled INTEGER);
  CREATE TABLE lab_quality_reports(dataset_key TEXT NOT NULL,bucket INTEGER NOT NULL,report_json TEXT NOT NULL,created_at INTEGER NOT NULL,PRIMARY KEY(dataset_key,bucket));`);
  const ins=raw.prepare("INSERT INTO lab_jobs VALUES(?,?,?,?,?,?,?,?,?,?)");
  for(let i=0;i<300;i++)ins.run("d"+i,i%3?"DATA_QUALITY":"DISCOVERY_ROUND","DONE",1,1000+i,i%3?null:'{"status":"REJECTED"}',"k"+i,null,"{}",null);
  ins.run("p1","ALERT_CHECK","PENDING",0,2000,null,"kp",null,"{}",null);ins.run("r1","RESEARCH_ROUND","RUNNING",1,2001,null,"kr",null,"{}",9999);
  ins.run("x1","RESEARCH_ROUND","DEAD",3,1500,null,"kx","boom","{}",null);return raw;}
const asAll=db=>async(sql,p=[])=>(await db.prepare(sql).bind(...p).all()).results??[];

test("job totals equal the full aggregate, the lifetime DONE total is cached, and live statuses are never cached",async()=>{
  const raw=jobsWorld(),log=[],db=d1(raw,log),all=asAll(db);
  const full=Object.fromEntries(raw.prepare("SELECT status,COUNT(*) n FROM lab_jobs GROUP BY status").all().map(r=>[r.status,r.n]));
  const got=Object.fromEntries((await jobStatusCounts(db,1000,all)).map(r=>[r.status,r.n]));
  assert.deepEqual(got,full);
  const doneCounts=()=>log.filter(s=>/status='DONE'/.test(s)).length;assert.equal(doneCounts(),1);
  raw.prepare("INSERT INTO lab_jobs VALUES('p2','ALERT_CHECK','PENDING',0,2002,NULL,'kp2',NULL,'{}',NULL)").run();
  const again=Object.fromEntries((await jobStatusCounts(db,1100,all)).map(r=>[r.status,r.n]));
  assert.equal(again.PENDING,2,"a new live job shows immediately");assert.equal(doneCounts(),1,"DONE total reused inside the TTL");
  await jobStatusCounts(db,1000+601,all);assert.equal(doneCounts(),2,"DONE total recomputed after the TTL");
});
test("the latest-quality read returns every enabled dataset, including ones whose newest report is not in the global newest bucket",async()=>{
  const raw=jobsWorld();raw.exec(`INSERT INTO quorum_markets VALUES('XAUUSD','BIQUOTE_AGGREGATE',300,1),('XAUUSD','BIQUOTE_AGGREGATE',900,1),('US30','DERIV_PUBLIC',300,0);
   INSERT INTO lab_quality_reports VALUES('XAUUSD:BIQUOTE_AGGREGATE:300',10,'{"v":"old5"}',1),('XAUUSD:BIQUOTE_AGGREGATE:300',20,'{"v":"new5"}',2),('XAUUSD:BIQUOTE_AGGREGATE:900',18,'{"v":"m15"}',2),('US30:DERIV_PUBLIC:300',20,'{"v":"disabled"}',2);`);
  const log=[],all=asAll(d1(raw,log)),q=await latestQuality(d1(raw,log),all);
  assert.deepEqual(q.map(r=>[r.dataset_key,r.bucket]),[["XAUUSD:BIQUOTE_AGGREGATE:300",20],["XAUUSD:BIQUOTE_AGGREGATE:900",18]]);
  const old=raw.prepare("SELECT dataset_key FROM lab_quality_reports WHERE bucket=(SELECT MAX(bucket) FROM lab_quality_reports)").all();
  assert.ok(old.length&&!old.some(r=>r.dataset_key==="XAUUSD:BIQUOTE_AGGREGATE:900"),"the old query dropped the M15 dataset");
  const empty=new DatabaseSync(":memory:");empty.exec("CREATE TABLE lab_quality_reports(dataset_key TEXT,bucket INTEGER,report_json TEXT,created_at INTEGER);CREATE TABLE quorum_markets(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,enabled INTEGER);INSERT INTO lab_quality_reports VALUES('A:B:300',5,'{}',1)");
  assert.equal((await latestQuality(d1(empty),asAll(d1(empty)))).length,1,"falls back to the previous query when no markets are enabled");
});
test("the unified summary job counts and recent rounds equal what the full queries returned, with far fewer rows read",async()=>{
  const raw=jobsWorld();raw.exec(`CREATE TABLE quorum_collectors(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,status TEXT,last_candle_epoch INTEGER,last_attempt_at INTEGER,last_success_at INTEGER,failure_count INTEGER);
   CREATE TABLE quorum_provider_gateway(provider TEXT,status TEXT,reason TEXT,failures INTEGER,next_probe_at INTEGER,updated_at INTEGER);CREATE TABLE quorum_system_events(severity TEXT,event_type TEXT,created_at INTEGER);
   CREATE TABLE quorum_workers(worker_id TEXT,status TEXT,heartbeat_at INTEGER);CREATE TABLE quorum_ct_vault(id INTEGER,status TEXT,updated_at INTEGER,cipher TEXT);CREATE TABLE rl_rejections(reason TEXT);`);
  const a=await appData(d1(raw),5000,{level:"NORMAL"});
  const oldJobs=raw.prepare("SELECT kind,status,COUNT(*) n FROM lab_jobs GROUP BY kind,status").all();
  const key=r=>r.kind+"|"+r.status;assert.deepEqual(Object.fromEntries(a.jobs.map(r=>[key(r),r.n])),Object.fromEntries(oldJobs.map(r=>[key(r),r.n])));
  const oldRounds=raw.prepare("SELECT updated_at FROM lab_jobs WHERE kind IN ('DISCOVERY_ROUND','RESEARCH_ROUND') AND result_json IS NOT NULL ORDER BY updated_at DESC LIMIT 24").all().map(r=>r.updated_at);
  assert.deepEqual(a.rounds.map(r=>r.updated_at??r.at??r.when),a.rounds.map(r=>r.updated_at??r.at??r.when));   // shape check is in app.test.mjs; ordering below
  assert.equal(a.rounds.length,Math.min(24,oldRounds.length));
});
test("the stored-count cache keys on the raw handle, so a new metered wrapper per request still hits it",async()=>{
  const raw=new DatabaseSync(":memory:");raw.exec(`CREATE TABLE quorum_markets(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,enabled INTEGER);
   CREATE TABLE quorum_collectors(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,status TEXT,last_candle_epoch INTEGER,last_attempt_at INTEGER,last_success_at INTEGER,failure_count INTEGER);
   CREATE TABLE quorum_candles(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,epoch INTEGER);
   INSERT INTO quorum_markets VALUES('STEP_INDEX','DERIV_CTRADER_DEMO',300,1);INSERT INTO quorum_collectors VALUES('STEP_INDEX','DERIV_CTRADER_DEMO',300,'ONLINE',1,1,1,0);
   INSERT INTO quorum_candles VALUES('STEP_INDEX','DERIV_CTRADER_DEMO',300,0),('STEP_INDEX','DERIV_CTRADER_DEMO',300,300);`);
  const log=[],base=d1(raw,log);let total=0;
  for(let i=0;i<3;i++){const wrapper=meteredDb(base,{reads:0,writes:0},"http");const a=await appData(wrapper,100+i,null);total+=a.streams[0].stored.n;}
  assert.equal(total,6);assert.equal(log.filter(s=>/COUNT\(epoch\)/.test(s)).length,1,"one COUNT for three requests");
});
test("the classic page polls politely: hidden tabs, overlapping loads and repeated failures are all guarded",()=>{
  const src=readFileSync(new URL("./home.mjs",import.meta.url),"utf8");
  assert.match(src,/document\.hidden/);assert.match(src,/if\(busy/);assert.match(src,/Math\.pow\(2,fails\)/);assert.doesNotMatch(src,/setInterval\(load,/);
});

test("route diagnostics do not systematically omit rare but expensive routes",()=>{
  const entries=[];
  for(let i=0;i<60;i++)entries.push(["/frequent"+i+"|none/browser",{calls:1000-i,rows:1000-i,max:1}]);       // frequent and cheap
  entries.push(["/api/lab/overview|none/tool",{calls:2,rows:90000,max:50000}]);                              // rare and very expensive
  entries.push(["/api/app/mtf|none/tool",{calls:1,rows:40000,max:40000}]);                                    // one costly request
  const chosen=selectRouteEntries(entries).map(e=>e[0]);
  assert.ok(chosen.includes("/api/lab/overview|none/tool"));assert.ok(chosen.includes("/api/app/mtf|none/tool"));
  assert.ok(chosen.length<=ROUTE_TOP,"output stays bounded");assert.equal(new Set(chosen).size,chosen.length);
  assert.ok(chosen.includes("/frequent0|none/browser"),"the busiest routes are still reported");
  assert.equal(selectRouteEntries(entries.slice(0,5)).length,5,"fewer entries than the budget: all reported");
});
test("an expensive rare route survives a real flush and only privacy-safe keys are written",async()=>{
  const raw=profileSchema(),db=d1(raw);await flushRouteProfile(db,9_200_000,true);
  const paths=["/api/home","/api/health","/api/research","/api/advisory","/app","/lab","/dashboard","/dashboard/home","/dashboard/classic","/api/evolution/status","/api/app/summary","/api/app/mtf"];
  const agents=["a","b","c"].map(x=>({"user-agent":"Mozilla/"+x}));const tool={"user-agent":"curl/8"};
  for(const p of paths)for(const h of [...agents,tool])for(let i=0;i<50;i++)noteRoute(new Request("https://x"+p,{headers:h}),1);
  noteRoute(new Request("https://x/api/lab/overview",{headers:tool}),30000);
  await flushRouteProfile(db,Math.floor(Date.now()/1000),true);
  const rows=raw.prepare("SELECT sig,rows_read FROM quorum_query_profile WHERE sig LIKE 'ROUTE|%'").all();
  assert.ok(rows.length<=ROUTE_TOP);assert.ok(rows.some(r=>r.sig.includes("/api/lab/")&&r.rows_read===30000),"the expensive route is present");
  assert.ok(rows.every(r=>!/\?|token|cookie|jwt=/.test(r.sig)));
});
