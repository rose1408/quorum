import test from "node:test";import assert from "node:assert/strict";import {parseCalendar,shadowStep,initialShadow,statisticalAudit,v8Variants} from "./worker.mjs";
test("calendar checks provider date and symbol provenance",()=>{const date="2026-11-30",p={msg_type:"trading_times",req_id:1,echo_req:{trading_times:date},trading_times:{markets:[{submarkets:[{symbols:[{underlying_symbol:"stpRNG",times:{open:["00:00"],close:["23:59"]}}]}]}]}};assert.equal(parseCalendar(p,date)[0].symbol,"STEP_INDEX");assert.throws(()=>parseCalendar(p,"2026-12-01"),/CALENDAR_RESPONSE_INVALID/)});
test("shadow checkpoint persists partial exits, no lookahead, stop first",()=>{const v=v8Variants("STEP_INDEX",300,0)[0],bars=Array.from({length:43},(_,i)=>({epoch:(i+1)*300,open:100+i,high:101.2+i,low:99.9+i,close:100.9+i}));bars[40].high=bars[40].open+2;const a=shadowStep(initialShadow(),bars,40,v);assert.ok(a.events.some(x=>x.type==="OPEN"));assert.deepEqual(a,shadowStep(initialShadow(),bars.slice(0,41),40,v));const b=shadowStep(JSON.parse(JSON.stringify(a.state)),bars,41,v,true);assert.equal(b.state.position,null);assert.ok(b.state.equity>0)});
test("statistics cannot certify short or dependent samples",()=>{assert.equal(statisticalAudit([1,2],10).status,"INSUFFICIENT_WINDOWS");const r=statisticalAudit(Array(30).fill(1),12);assert.equal(r.status,"DESCRIPTIVE_ONLY_DEPENDENCE_UNVERIFIED");assert.ok(r.adjustedSignLower<1)});

test("combined fixed initial stop reserve cannot exceed 0.5 normalized units across four slots",()=>{const v=v8Variants("STEP_INDEX",300,0)[0],bars=Array.from({length:42},(_,i)=>({epoch:(i+1)*300,open:100+i*.1,high:100.3+i*.1,low:99.95+i*.1,close:100.15+i*.1})),a=initialShadow();a.equity=1000;a.dayStart=1000;a.peak=1000;const r=shadowStep(a,bars,40,{...v,target:10});const p=r.state.position;if(p)assert.ok(p.size*(p.risk+p.cost)<=.125+1e-12);assert.ok(r.events.some(e=>e.type==="OPEN"));});

import {DatabaseSync} from "node:sqlite";import {readFileSync} from "node:fs";import {shadowCycle} from "./worker.mjs";
test("shadow account advances one closed bar atomically, restart preserves checkpoint, gap blocks replacement",async()=>{
 const raw=new DatabaseSync(":memory:");
 raw.exec("CREATE TABLE quorum_schema(version INTEGER PRIMARY KEY,description TEXT);CREATE TABLE quorum_candles(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,epoch INTEGER,open REAL,high REAL,low REAL,close REAL,PRIMARY KEY(symbol,provider,timeframe_seconds,epoch));");
 raw.exec(readFileSync(new URL("./v9-schema.sql",import.meta.url),"utf8"));
 const db={prepare(sql){let args=[];const stmt=raw.prepare(sql);return {bind(...a){args=a;return this},async first(){return stmt.get(...args)??null},async all(){return {results:stmt.all(...args)}},async run(){return stmt.run(...args)}}},async batch(stmts){raw.exec("BEGIN");try{for(const s of stmts)await s.run();raw.exec("COMMIT")}catch(e){raw.exec("ROLLBACK");throw e}}};
 const key=["STEP_INDEX","DERIV_PUBLIC",300],v=v8Variants("STEP_INDEX",300,0)[0],start=41*300,insert=raw.prepare("INSERT INTO quorum_candles VALUES(?,?,?,?,?,?,?,?)");
 for(let i=1;i<=42;i++)insert.run(...key,i*300,100+i*.1,100.3+i*.1,99.95+i*.1,100.15+i*.1);
 raw.prepare("INSERT INTO quorum_shadow_accounts VALUES (?,?,?,?,?,?,?,'ACTIVE',?,?,?)").run("test",...key,JSON.stringify(v),start,start,JSON.stringify(initialShadow()),start-1,start-1);
 assert.equal(await shadowCycle(db,key,start+300),"SHADOW_BAR_STORED");
 const a=raw.prepare("SELECT next_epoch,account_json FROM quorum_shadow_accounts").get();assert.equal(a.next_epoch,start+300);
 assert.equal(await shadowCycle(db,key,start+300),"SHADOW_AWAITING_BAR");
 assert.equal(await shadowCycle(db,key,start+600),"SHADOW_BAR_STORED");
 assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_shadow_bars").get().n,2);
 assert.equal(await shadowCycle(db,key,start+900+3600),"SHADOW_GAP_SUSPENDED");
 assert.equal(raw.prepare("SELECT state FROM quorum_shadow_accounts").get().state,"GAP_SUSPENDED");
 raw.close();
});
