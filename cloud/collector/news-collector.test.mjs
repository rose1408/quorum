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
