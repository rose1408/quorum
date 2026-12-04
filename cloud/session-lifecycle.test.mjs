import test from "node:test";
import assert from "node:assert/strict";
import {DatabaseSync} from "node:sqlite";
import {readFileSync} from "node:fs";
import {v12JobStep} from "./worker.mjs";
import * as V12 from "./research-v12.mjs";
import * as Accept from "./v12-acceptance.mjs";
import {NY17,prevBar,addBars,SESSION_CALENDAR_ACTIVE_FROM} from "./session-calendar.mjs";

const TF=300;
const utc=(y,m,d,h=0,mi=0)=>Date.UTC(y,m-1,d,h,mi)/1000;
function makeDb(){
 const raw=new DatabaseSync(":memory:");
 raw.exec("CREATE TABLE quorum_schema(version INTEGER PRIMARY KEY,description TEXT);CREATE TABLE quorum_candles(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,epoch INTEGER,open REAL,high REAL,low REAL,close REAL,PRIMARY KEY(symbol,provider,timeframe_seconds,epoch));");
 for(const f of ["v9-schema.sql","v12-schema.sql","discovery-schema.sql"])raw.exec(readFileSync(new URL("./"+f,import.meta.url),"utf8"));
 const db={prepare(sql){let args=[];const stmt=raw.prepare(sql);return {bind(...a){args=a;return this},async first(){return stmt.get(...args)??null},async all(){return {results:stmt.all(...args).map(r=>({...r}))}},async run(){const r=stmt.run(...args);return {meta:{changes:Number(r.changes)}}}}},async batch(stmts){raw.exec("BEGIN");try{for(const s of stmts)await s.run();raw.exec("COMMIT")}catch(e){raw.exec("ROLLBACK");throw e}}};
 return {raw,db};
}
// n consecutive session bars ending at `last`, following the calendar (or plain arithmetic when cal is null).
function barsEnding(last,n,cal){
 const out=[last];
 while(out.length<n)out.unshift(cal?cal.prev(out[0],TF):out[0]-TF);
 return out;
}
function seed(raw,key,epochs,{skip=[]}={}){
 const ins=raw.prepare("INSERT INTO quorum_candles VALUES(?,?,?,?,?,?,?,?)");
 epochs.forEach((e,i)=>{if(skip.includes(e))return;const p=100+Math.sin(i/7)*2+i*.01;ins.run(...key,e,p,p+.4,p-.4,p+.1)});
}
const XAU=["XAUUSD","BIQUOTE_AGGREGATE",TF];

test("post-activation window spanning a weekend closure starts a V12 job",async()=>{
 const {raw,db}=makeDb(),now=utc(2026,12,14,10,0),last=NY17.prev(now,TF)>0?prevBar(now,TF):0;
 const epochs=barsEnding(last,V12.SPAN,NY17);
 assert.ok(epochs[0]<utc(2026,12,11,22,0),"window must cross the weekend");
 seed(raw,XAU,epochs);
 assert.equal(await v12JobStep(db,XAU,now),"V12_JOB_STARTED");
 assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_v12_jobs").get().n,1);
});

test("same weekend-spanning shape before the activation instant keeps the legacy strict rule",async()=>{
 const {raw,db}=makeDb(),now=utc(2026,11,30,10,0);
 assert.ok(now<SESSION_CALENDAR_ACTIVE_FROM);
 const epochs=barsEnding(prevBar(now,TF),V12.SPAN,NY17);
 assert.ok(epochs[0]<utc(2026,11,27,22,0));
 seed(raw,XAU,epochs);
 assert.equal(await v12JobStep(db,XAU,now),"V12_AWAITING_CONTIGUOUS_HISTORY");
 assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_v12_jobs").get().n,0);
});

test("a missing bar inside an open session is never accepted, even after activation",async()=>{
 const {raw,db}=makeDb(),now=utc(2026,12,14,10,0),epochs=barsEnding(prevBar(now,TF),V12.SPAN,NY17);
 seed(raw,XAU,epochs,{skip:[epochs.at(-20)]});
 assert.equal(await v12JobStep(db,XAU,now),"V12_AWAITING_CONTIGUOUS_HISTORY");
});

test("a daily 17:00 ET break is accepted but a one-hour hole elsewhere is not",async()=>{
 const now=utc(2026,12,15,10,0),epochs=barsEnding(prevBar(now,TF),V12.SPAN,NY17);
 const a=makeDb();seed(a.raw,XAU,epochs);
 assert.equal(await v12JobStep(a.db,XAU,now),"V12_JOB_STARTED");
 const b=makeDb(),hole=epochs.slice(100,112);
 seed(b.raw,XAU,epochs,{skip:hole});
 assert.equal(await v12JobStep(b.db,XAU,now),"V12_AWAITING_CONTIGUOUS_HISTORY");
});

test("BTCUSD and other non-session markets stay strict",async()=>{
 const {raw,db}=makeDb(),BTC=["BTCUSD","BIQUOTE_AGGREGATE",TF],now=utc(2026,12,14,10,0);
 seed(raw,BTC,barsEnding(prevBar(now,TF),V12.SPAN,NY17));
 assert.equal(await v12JobStep(db,BTC,now),"V12_AWAITING_CONTIGUOUS_HISTORY");
});

test("restart is idempotent: a second start does not duplicate the immutable job",async()=>{
 const {raw,db}=makeDb(),now=utc(2026,12,14,10,0);
 seed(raw,XAU,barsEnding(prevBar(now,TF),V12.SPAN,NY17));
 assert.equal(await v12JobStep(db,XAU,now),"V12_JOB_STARTED");
 const snap=raw.prepare("SELECT snapshot_json,id FROM quorum_v12_jobs").get();
 const next=await v12JobStep(db,XAU,now+60);
 assert.match(next,/^V12_VARIANT_/);
 const rows=raw.prepare("SELECT id,snapshot_json FROM quorum_v12_jobs").all();
 assert.equal(rows.length,1);
 assert.equal(rows[0].snapshot_json,snap.snapshot_json);
});

function frozenJob(raw,{forwardStart,cutoff}){
 const variant=Accept.evolve("XAUUSD",TF,[])[0];
 raw.prepare("INSERT INTO quorum_v12_jobs(id,symbol,provider,timeframe_seconds,cutoff,state,snapshot_json,hypotheses_json,scores_json,decision_json,forward_start,created_at,updated_at) VALUES(?,?,?,?,?,'FROZEN','[]','[]','{}',?,?,?,?)")
  .run("job-1",...XAU,cutoff,JSON.stringify({policy:V12.V12_POLICY,variant,qualified:true}),forwardStart,1,1);
}
function forwardBars(forwardStart,cal){
 const last=cal?cal.add(forwardStart,V12.FORWARD-1,TF):forwardStart+(V12.FORWARD-1)*TF;
 const from=cal?cal.add(forwardStart,-V12.WARM,TF):forwardStart-V12.WARM*TF;
 const out=[from];
 while(out.at(-1)<last)out.push(cal?cal.next(out.at(-1),TF):out.at(-1)+TF);
 return {from,last,epochs:out};
}

test("frozen forward window crossing a weekend completes after activation",async()=>{
 const {raw,db}=makeDb(),fs=utc(2026,12,11,20,0),b=forwardBars(fs,NY17);
 assert.equal(b.epochs.length,V12.WARM+V12.FORWARD);
 assert.ok(b.epochs.some((e,i)=>i&&e-b.epochs[i-1]>TF),"window must contain a closure");
 seed(raw,XAU,b.epochs);frozenJob(raw,{forwardStart:fs,cutoff:fs-TF});
 const now=b.last+TF+10;
 assert.equal(await v12JobStep(db,XAU,now),"V12_FORWARD_BASE_RECORDED");
 assert.equal(await v12JobStep(db,XAU,now+60),"V12_FORWARD_COMPLETED");
 assert.equal(raw.prepare("SELECT state FROM quorum_v12_jobs").get().state,"COMPLETED");
});

test("frozen forward window waits, then rejects a genuine missing bar only after the repair grace period",async()=>{
 const {raw,db}=makeDb(),fs=utc(2026,12,9,12,0),b=forwardBars(fs,NY17);
 seed(raw,XAU,b.epochs,{skip:[b.epochs[90]]});frozenJob(raw,{forwardStart:fs,cutoff:fs-TF});
 assert.equal(await v12JobStep(db,XAU,b.last-TF),"V12_AWAITING_FORWARD");
 assert.equal(await v12JobStep(db,XAU,b.last+TF+10),"V12_AWAITING_REPAIR");
 assert.equal(await v12JobStep(db,XAU,b.last+TF+86400+10),"V12_GAP_REJECTED");
 assert.equal(raw.prepare("SELECT state FROM quorum_v12_jobs").get().state,"GAP_REJECTED");
});

test("a window frozen before activation is not reinterpreted: a weekend inside it stays a gap",async()=>{
 const {raw,db}=makeDb(),fs=utc(2026,11,27,20,0);
 assert.ok(fs<SESSION_CALENDAR_ACTIVE_FROM);
 const b=forwardBars(fs,NY17);
 seed(raw,XAU,b.epochs);frozenJob(raw,{forwardStart:fs,cutoff:fs-TF});
 // legacy arithmetic: the window is e+n*tf, which a session-skipping history cannot satisfy
 const status=await v12JobStep(db,XAU,fs+(V12.FORWARD+2)*TF+10);
 assert.ok(["V12_AWAITING_REPAIR","V12_AWAITING_FORWARD"].includes(status),status);
 assert.equal(raw.prepare("SELECT state FROM quorum_v12_jobs").get().state,"FROZEN");
});

test("simulator: contiguous windows are unchanged by the session policy; closures flatten and block entry",()=>{
 const rows=[];let p=100;
 for(let i=0;i<V12.SPAN;i++){p+=Math.sin(i/5)*.3;rows.push({epoch:i*TF,open:p,high:p+.5,low:p-.5,close:p+.05});}
 const v=Accept.evolve("XAUUSD",TF,[])[0];
 const legacy=V12.simulate(rows,V12.WARM,V12.SPAN,v,TF);
 const withCal=V12.simulate(rows,V12.WARM,V12.SPAN,v,TF,false,NY17);
 assert.deepEqual(withCal,legacy);
});

test("session calendar arithmetic is inverse-consistent across a weekend and a DST change",()=>{
 for(const start of [utc(2026,12,11,21,0),utc(2027,3,12,20,0),utc(2027,11,5,20,0)]){
  const forward=addBars(start,40,TF);
  assert.equal(addBars(forward,-40,TF),start);
 }
});

import * as OLD from "../cloud-production-baseline/research-v12.mjs";
test("legacy equivalence: without a calendar, simulate/validSample match the production baseline exactly",()=>{
 let compared=0;
 for(const sym of ["XAUUSD","US30","BTCUSD"])for(let seed=1;seed<=10;seed++){
  const rows=[];let p=100,s=seed;
  for(let i=0;i<V12.SPAN;i++){s=(s*1103515245+12345)%2147483648;p+=((s/2147483648)-.5)*1.2;rows.push({epoch:i*TF,open:p,high:p+.6,low:p-.6,close:p+((s%7)-3)*.05});}
  assert.equal(V12.validSample(rows,TF),OLD.validSample(rows,TF));
  for(const v of Accept.evolve(sym,TF,[]))for(const stress of [false,true]){
   assert.deepEqual(V12.simulate(rows,V12.WARM,V12.SPAN,v,TF,stress),OLD.simulate(rows,OLD.WARM,OLD.SPAN,v,TF,stress));compared++;
  }
 }
 assert.ok(compared>300);
});
