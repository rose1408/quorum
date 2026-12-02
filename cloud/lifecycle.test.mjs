import test from "node:test";
import assert from "node:assert/strict";
import {DatabaseSync} from "node:sqlite";
import {readFileSync} from "node:fs";
import {researchCycle} from "./worker.mjs";
function fixture(){
 const raw=new DatabaseSync(":memory:");
 raw.exec(`CREATE TABLE quorum_schema(version INTEGER PRIMARY KEY,description TEXT);
 CREATE TABLE quorum_markets(symbol TEXT,provider TEXT,provider_symbol TEXT,asset_class TEXT,timeframe_seconds INTEGER,enabled INTEGER,PRIMARY KEY(symbol,provider,timeframe_seconds));
 CREATE TABLE quorum_candles(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,epoch INTEGER,open REAL,high REAL,low REAL,close REAL,PRIMARY KEY(symbol,provider,timeframe_seconds,epoch));`);
 raw.exec(readFileSync(new URL("./research-schema.sql",import.meta.url),"utf8"));
 const db={prepare(sql){let args=[];const stmt=raw.prepare(sql);return {bind(...a){args=a;return this},async first(){return stmt.get(...args)??null},async all(){return {results:stmt.all(...args)}},async run(){return stmt.run(...args)}}},async batch(stmts){raw.exec("BEGIN");try{for(const s of stmts)await s.run();raw.exec("COMMIT")}catch(e){raw.exec("ROLLBACK");throw e}}};
 const key=["STEP_INDEX","DERIV_PUBLIC",300],put=raw.prepare("INSERT INTO quorum_candles VALUES(?,?,?,?,?,?,?,?)");
 function add(start,end){for(let i=start;i<=end;i++){const p=100+i;put.run(...key,i*300,p,p+2,p-.2,p+1.6)}}
 return {raw,db,key,add};
}
test("frozen window is prospective, persists, completes once and isolates streams",async()=>{
 const {raw,db,key,add}=fixture();add(1,80);
 assert.equal(await researchCycle(db,key,81*300),"TRIAL_FROZEN");
 const pending=raw.prepare("SELECT * FROM quorum_cloud_trials").get();
 assert.equal(pending.forward_start,81*300);
 assert.equal(await researchCycle(db,key,81*300),"AWAITING_FORWARD_BARS");
 add(81,104);
 assert.equal(await researchCycle(db,key,105*300),"FORWARD_WINDOW_COMPLETED");
 const complete=raw.prepare("SELECT * FROM quorum_cloud_trials").get(),result=JSON.parse(complete.result_json);
 assert.equal(result.prospective,true);assert.equal(result.first,81*300);assert.equal(result.last,104*300);
 const n=raw.prepare("SELECT COUNT(*) AS n FROM quorum_cloud_paper").get().n;
 assert.ok(n>0);
 await researchCycle(db,key,105*300);
 assert.equal(raw.prepare("SELECT COUNT(*) AS n FROM quorum_cloud_paper").get().n,n);
 assert.equal(await researchCycle(db,["XAUUSD","DERIV_PUBLIC",900],105*300),"NO_DATA");
 raw.close();
});
test("gap within frozen cohort is explicitly rejected",async()=>{
 const {raw,db,key,add}=fixture();add(1,80);await researchCycle(db,key,81*300);
 add(82,105);assert.equal(await researchCycle(db,key,106*300),"GAP_REJECTED");
 assert.equal(raw.prepare("SELECT state FROM quorum_cloud_trials").get().state,"GAP_REJECTED");
 assert.equal(raw.prepare("SELECT COUNT(*) AS n FROM quorum_cloud_paper").get().n,0);raw.close();
});
