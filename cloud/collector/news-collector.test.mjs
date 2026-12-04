import test from "node:test";
import assert from "node:assert/strict";
import {normalizeEvent,parseNum,computeActual,storeEvents,fillActuals,run,BLS_MAP} from "./news-collector.mjs";

const nfp={title:"Non-Farm Employment Change",country:"USD",date:"2026-12-04T08:30:00-05:00",impact:"High",forecast:"180K",previous:"150K"};
const rel=Math.floor(Date.parse(nfp.date)/1000);
const month=(y,m,v)=>({year:String(y),period:"M"+String(m).padStart(2,"0"),value:String(v)});

test("parses calendar numbers and units",()=>{
  assert.deepEqual(parseNum("180K"),{num:180,unit:"K"});
  assert.deepEqual(parseNum("-0.3%"),{num:-0.3,unit:"%"});
  assert.deepEqual(parseNum("7.44M"),{num:7.44,unit:"M"});
  assert.equal(parseNum("").num,null);
  assert.equal(parseNum("1|2").num,null);
});

test("normalizes an event and drops malformed or low-value ones",()=>{
  const e=normalizeEvent(nfp);
  assert.equal(e.release,rel);assert.equal(e.forecastNum,180);assert.equal(e.unit,"K");assert.equal(e.key,`USD|${nfp.title}|${rel}`);
  assert.equal(normalizeEvent({...nfp,date:"garbage"}),null);
  assert.equal(normalizeEvent({...nfp,impact:"Holiday"}),null);
  assert.equal(normalizeEvent({...nfp,country:"Mars rover"}),null);
  assert.equal(normalizeEvent({...nfp,impact:"Low",country:"EUR"}),null);
  assert.ok(normalizeEvent({...nfp,impact:"Low"}));
});

test("computes official actuals only when the reported month is published",()=>{
  const series={data:[month(2026,11,159500),month(2026,10,159320),month(2026,9,159100)]};
  assert.deepEqual(computeActual(BLS_MAP["Non-Farm Employment Change"],series,rel),{num:180,text:"180K"});
  assert.equal(computeActual(BLS_MAP["Non-Farm Employment Change"],{data:[month(2026,10,159320),month(2026,9,159100)]},rel),null,"November not published yet");
  const cpi={data:[month(2026,11,101),month(2026,10,100)]};
  assert.equal(computeActual(BLS_MAP["CPI m/m"],cpi,Date.parse("2026-12-10T13:30:00Z")/1000).text,"1%");
  const yy={data:[month(2026,11,103),month(2025,11,100)]};
  assert.equal(computeActual(BLS_MAP["CPI y/y"],yy,Date.parse("2026-12-10T13:30:00Z")/1000).text,"3%");
  assert.equal(computeActual(BLS_MAP["Unemployment Rate"],{data:[month(2026,11,4.2)]},rel).text,"4.2%");
});

function fakeDb(pending=[]){
  const calls=[];
  const query=async(sql,params=[])=>{calls.push([sql,params]);if(sql.startsWith("SELECT event_key"))return pending;return [];};
  return {query,calls};
}

test("stores events in parameter-safe chunks and freezes the forecast at release",async()=>{
  const db=fakeDb(),events=Array.from({length:15},(_,i)=>normalizeEvent({...nfp,title:"E"+i}));
  await storeEvents(db.query,events,rel-3600);
  assert.equal(db.calls.length,3);
  for(const [sql,params] of db.calls){assert.ok(params.length<=100);assert.match(sql,/excluded\.last_seen_at<quorum_news_events\.release_at/);}
});

test("fills an actual once, never overwrites an existing one, ignores titles with no source",async()=>{
  const pending=[{event_key:"k1",title:nfp.title,release_at:rel},{event_key:"k2",title:"ISM Manufacturing PMI",release_at:rel}];
  const db=fakeDb(pending);
  const fetcher=async()=>({ok:true,json:async()=>({status:"REQUEST_SUCCEEDED",Results:{series:[{seriesID:"CES0000000001",data:[month(2026,11,159500),month(2026,10,159320)]}]}})});
  const r=await fillActuals(db.query,rel+60,fetcher);
  assert.equal(r.filled,1);
  const upd=db.calls.filter(c=>c[0].startsWith("UPDATE"));
  assert.equal(upd.length,1);assert.match(upd[0][0],/actual_text IS NULL/);assert.equal(upd[0][1][0],"180K");
});

test("run records health, tolerates a failed actuals source, and fails closed on an empty feed",async()=>{
  const db=fakeDb([{event_key:"k1",title:nfp.title,release_at:rel}]);
  const fetcher=async url=>url.includes("bls")?{ok:false,status:500,json:async()=>({})}:url.includes("nextweek")?{ok:false,status:404}:{ok:true,json:async()=>[nfp]};
  const r=await run({query:db.query,now:rel+60,fetcher});
  assert.equal(r.ok,true);assert.equal(r.status,"PARTIAL_BLS_HTTP_500");
  const bad=await run({query:fakeDb().query,now:rel,fetcher:async()=>({ok:false,status:429})});
  assert.equal(bad.ok,false);assert.equal(bad.status,"FAILED_HTTP_429");
});

import {computeFredActual,parseFredCsv,fillFredActuals,FRED_MAP} from "../news-core.mjs";
const T=s=>Math.floor(Date.parse(s)/1000);
test("computes FRED actuals only when the observation exists",()=>{
  const pce=parseFredCsv("observation_date,PCEPILFE\n2026-09-01,100\n2026-10-01,100.3\n2026-11-01,.\n");
  assert.equal(pce.has("2026-11-01"),false);
  assert.deepEqual(computeFredActual(FRED_MAP["Core PCE Price Index m/m"],pce,T("2026-12-23T13:30:00Z")),null);
  pce.set("2026-11-01",100.6);
  assert.equal(computeFredActual(FRED_MAP["Core PCE Price Index m/m"],pce,T("2026-12-23T13:30:00Z")).text,"0.3%");
  const ff=parseFredCsv("observation_date,DFEDTARU\n2026-12-10,4.00\n");
  assert.equal(computeFredActual(FRED_MAP["Federal Funds Rate"],ff,T("2026-12-09T19:00:00Z")).text,"4.00%");
  const ic=parseFredCsv("observation_date,ICSA\n2026-11-28,192000\n");
  assert.equal(computeFredActual(FRED_MAP["Unemployment Claims"],ic,T("2026-12-03T13:30:00Z")).text,"192K");
  const jo=parseFredCsv("observation_date,JTSJOL\n2026-10-01,7440\n");
  assert.equal(computeFredActual(FRED_MAP["JOLTS Job Openings"],jo,T("2026-12-01T15:00:00Z")).text,"7.44M");
});
test("fills FRED actuals once per hour window and never overwrites",async()=>{
  const rel=T("2026-12-03T13:30:00Z"),now=T("2026-12-03T16:05:00Z");
  const calls=[];
  const query=async(sql,p)=>{calls.push([sql,p]);return sql.startsWith("SELECT")?[{event_key:"k",title:"Unemployment Claims",release_at:rel}]:[];};
  const fetcher=async()=>({ok:true,text:async()=>"observation_date,ICSA\n2026-11-28,192000\n"});
  const r=await fillFredActuals(query,now,fetcher);
  assert.equal(r.filled,1);
  const upd=calls.find(c=>c[0].startsWith("UPDATE"));
  assert.match(upd[0],/actual_text IS NULL/);assert.equal(upd[1][0],"192K");
  assert.deepEqual(await fillFredActuals(query,T("2026-12-03T16:30:00Z"),fetcher),{filled:0,checked:0});
});

import {d1Client,d1Failure} from "./deriv-collector.mjs";
test("D1 failures keep a bounded, redacted diagnostic and classify the free-tier quota",async()=>{
  const long="x".repeat(400),tokenish="a1b2c3d4e5f6a7b8c9d0a1b2c3d4e5f6a7b8c9d0";
  const quota=d1Client({accountId:"a",databaseId:"d",token:"SECRET"},async()=>({ok:false,status:400,json:async()=>({success:false,errors:[{code:7500,message:"Your account has exceeded D1's free tier daily row read limit. Upgrade to a paid plan or wait until tomorrow (midnight UTC)."}]})}));
  await assert.rejects(quota("SELECT 1"),e=>e.message==="D1_QUOTA_EXCEEDED"&&e.status===400&&e.code===7500&&/free tier/.test(e.detail));
  const other=d1Client({accountId:"a",databaseId:"d",token:"SECRET"},async()=>({ok:false,status:400,json:async()=>({success:false,errors:[{code:7400,message:`bad SQL near SECRET ${tokenish} ${long}`}]})}));
  await assert.rejects(other("SELECT 1"),e=>e.message==="D1_HTTP_400"&&!e.detail.includes("SECRET")&&!e.detail.includes(tokenish)&&e.detail.length<=200);
  assert.equal(d1Failure(500,null).detail,null);
});

test("a failing store is reported as a failed run with a safe status instead of a crash",async()=>{
  const calls=[];
  const query=async(sql,params)=>{calls.push(sql);if(/INSERT INTO quorum_news_events/.test(sql)){throw d1Failure(400,{errors:[{code:7500,message:"exceeded D1's free tier daily row read limit"}]});}return [];};
  const r=await run({query,now:rel-60,fetcher:async url=>url.includes("nextweek")?{ok:false,status:404}:{ok:true,json:async()=>[nfp]}});
  assert.equal(r.ok,false);assert.equal(r.status,"FAILED_D1_QUOTA_EXCEEDED");assert.equal(r.d1Code,7500);
  assert.ok(calls.some(s=>/INSERT INTO quorum_workers/.test(s)),"heartbeat records the failure");
  const dead=await run({query:async()=>{throw d1Failure(400,null);},now:rel-60,fetcher:async url=>url.includes("nextweek")?{ok:false,status:404}:{ok:true,json:async()=>[nfp]}});
  assert.equal(dead.status,"FAILED_D1_HTTP_400");
});
