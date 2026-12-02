// Economic calendar collector: release time, consensus (forecast) and official actual, stored in the Quorum D1 database.
// Runs on GitHub Actions. Read-only public data, no accounts. Needs CF_ACCOUNT_ID, CF_D1_DATABASE_ID, CF_API_TOKEN.
// Consensus and release time come from the public weekly calendar feed (it publishes no actuals).
// Actuals come from the US Bureau of Labor Statistics public API for the releases that move gold and US30 most.
// Other releases keep a NULL actual: unsourced is stored as unsourced, never guessed.
import {d1Client} from "./deriv-collector.mjs";

export const FEEDS=["https://nfs.faireconomy.media/ff_calendar_thisweek.json","https://nfs.faireconomy.media/ff_calendar_nextweek.json"];
export const BLS_URL="https://api.bls.gov/publicAPI/v1/timeseries/data/";
const WORKER_ID="github-news-collector";

// title in the calendar feed -> how to compute the number from BLS series
export const BLS_MAP={
  "Non-Farm Employment Change":{series:"CES0000000001",kind:"level_change",unit:"K"},
  "Unemployment Rate":{series:"LNS14000000",kind:"rate",unit:"%"},
  "Average Hourly Earnings m/m":{series:"CES0500000003",kind:"mm",unit:"%"},
  "CPI m/m":{series:"CUSR0000SA0",kind:"mm",unit:"%"},
  "CPI y/y":{series:"CUUR0000SA0",kind:"yy",unit:"%"},
  "Core CPI m/m":{series:"CUSR0000SA0L1E",kind:"mm",unit:"%"},
  "Core CPI y/y":{series:"CUUR0000SA0L1E",kind:"yy",unit:"%"},
};

export function parseNum(text){
  const m=String(text??"").trim().match(/^(-?\d+(?:\.\d+)?)\s*([KMBT%]?)$/i);
  return m?{num:Number(m[1]),unit:m[2].toUpperCase()}:{num:null,unit:null};
}

export function normalizeEvent(item){
  const title=String(item?.title??"").trim(),country=String(item?.country??"").trim().toUpperCase();
  const release=Math.floor(Date.parse(item?.date)/1000);
  if(!title||!/^[A-Z]{2,4}$/.test(country)||!Number.isFinite(release)||release<=0)return null;
  const impact=String(item?.impact??"");
  if(!["High","Medium","Low"].includes(impact))return null;
  if(impact==="Low"&&country!=="USD")return null; // keep the table small: all medium/high, low only for USD
  const f=parseNum(item.forecast),p=parseNum(item.previous);
  const forecast=String(item.forecast??"").trim()||null,previous=String(item.previous??"").trim()||null;
  return {key:`${country}|${title}|${release}`,country,title,impact,release,unit:f.unit??p.unit??null,
    forecast,forecastNum:f.num,previous,previousNum:p.num};
}

const COLS="(event_key,country,title,impact,release_at,unit,forecast_text,forecast_num,forecast_first_text,previous_text,previous_num,first_seen_at,last_seen_at)";
export async function storeEvents(query,events,now){
  // Forecast and previous are frozen once the release time has passed (the feed rewrites them afterwards).
  const upsert=` ON CONFLICT(event_key) DO UPDATE SET impact=excluded.impact,last_seen_at=excluded.last_seen_at,
    forecast_text=CASE WHEN excluded.last_seen_at<quorum_news_events.release_at THEN excluded.forecast_text ELSE quorum_news_events.forecast_text END,
    forecast_num=CASE WHEN excluded.last_seen_at<quorum_news_events.release_at THEN excluded.forecast_num ELSE quorum_news_events.forecast_num END,
    previous_text=CASE WHEN excluded.last_seen_at<quorum_news_events.release_at THEN excluded.previous_text ELSE quorum_news_events.previous_text END,
    previous_num=CASE WHEN excluded.last_seen_at<quorum_news_events.release_at THEN excluded.previous_num ELSE quorum_news_events.previous_num END`;
  for(let i=0;i<events.length;i+=7){ // D1 allows 100 bound parameters per statement
    const chunk=events.slice(i,i+7);
    await query(`INSERT INTO quorum_news_events${COLS} VALUES ${chunk.map(()=>"(?,?,?,?,?,?,?,?,?,?,?,?,?)").join(",")}${upsert}`,
      chunk.flatMap(e=>[e.key,e.country,e.title,e.impact,e.release,e.unit,e.forecast,e.forecastNum,e.forecast,e.previous,e.previousNum,now,now]));
  }
}

export async function fetchFeeds(fetcher=globalThis.fetch){
  const events=[],errors=[];
  for(const url of FEEDS){
    try{
      const r=await fetcher(url,{headers:{"User-Agent":"quorum-research-collector (read-only public data)","Accept":"application/json"}});
      if(r.status===404&&url.includes("nextweek"))continue; // next week is not always published
      if(!r.ok){errors.push("HTTP_"+r.status);continue;}
      const body=await r.json();
      if(!Array.isArray(body)){errors.push("BAD_SHAPE");continue;}
      for(const item of body){const e=normalizeEvent(item);if(e)events.push(e);}
    }catch{errors.push("FETCH_FAILED");}
  }
  return {events,errors};
}

function seriesMap(series){
  const m=new Map();
  for(const d of series?.data??[]){
    const v=Number(d.value);
    if(/^M(0[1-9]|1[0-2])$/.test(d.period)&&Number.isFinite(v))m.set(`${d.year}-${d.period}`,v);
  }
  return m;
}
const prevMonth=(y,m)=>m===1?[y-1,12]:[y,m-1];
const key=(y,m)=>`${y}-M${String(m).padStart(2,"0")}`;
const round1=x=>Math.round(x*10)/10;

// The release at epoch reports the month before it. Returns null when BLS has not published that month yet.
export function computeActual(rule,seriesData,release){
  const d=new Date(release*1000),[ry,rm]=prevMonth(d.getUTCFullYear(),d.getUTCMonth()+1);
  const data=seriesMap(seriesData),cur=data.get(key(ry,rm));
  if(cur===undefined)return null;
  const [py,pm]=prevMonth(ry,rm);
  let num;
  if(rule.kind==="rate")num=cur;
  else if(rule.kind==="level_change"){const p=data.get(key(py,pm));if(p===undefined)return null;num=Math.round(cur-p);}
  else if(rule.kind==="mm"){const p=data.get(key(py,pm));if(!p)return null;num=round1((cur/p-1)*100);}
  else if(rule.kind==="yy"){const p=data.get(key(ry-1,rm));if(!p)return null;num=round1((cur/p-1)*100);}
  else return null;
  return {num,text:`${num}${rule.unit}`};
}

export async function fetchBls(seriesIds,year,fetcher=globalThis.fetch){
  const r=await fetcher(BLS_URL,{method:"POST",headers:{"Content-Type":"application/json"},
    body:JSON.stringify({seriesid:seriesIds,startyear:String(year-2),endyear:String(year)})});
  if(!r.ok)throw Error("BLS_HTTP_"+r.status);
  const body=await r.json();
  if(body?.status!=="REQUEST_SUCCEEDED"||!Array.isArray(body?.Results?.series))throw Error("BLS_BAD_RESPONSE");
  return Object.fromEntries(body.Results.series.map(s=>[s.seriesID,s]));
}

export async function fillActuals(query,now,fetcher){
  const pending=(await query(
    "SELECT event_key,title,release_at FROM quorum_news_events WHERE country='USD' AND actual_text IS NULL AND release_at<=? AND release_at>=?",
    [now,now-4*86400])).filter(e=>BLS_MAP[e.title]);
  if(!pending.length)return {filled:0,checked:0};
  const ids=[...new Set(pending.map(e=>BLS_MAP[e.title].series))];
  const data=await fetchBls(ids,new Date(now*1000).getUTCFullYear(),fetcher);
  let filled=0;
  for(const e of pending){
    const rule=BLS_MAP[e.title],a=computeActual(rule,data[rule.series],e.release_at);
    if(!a)continue;
    await query("UPDATE quorum_news_events SET actual_text=?,actual_num=?,actual_source='BLS',actual_observed_at=? WHERE event_key=? AND actual_text IS NULL",[a.text,a.num,now,e.event_key]);
    filled++;
  }
  return {filled,checked:pending.length};
}

export async function run({query,now=Math.floor(Date.now()/1000),fetcher=globalThis.fetch}){
  const beat=status=>query("INSERT INTO quorum_workers(worker_id,worker_type,status,heartbeat_at) VALUES (?,?,?,?) ON CONFLICT(worker_id) DO UPDATE SET status=excluded.status,heartbeat_at=excluded.heartbeat_at",[WORKER_ID,"collector",status,now]);
  const {events,errors}=await fetchFeeds(fetcher);
  if(events.length)await storeEvents(query,events,now);
  let actuals={filled:0,checked:0},actualError=null;
  try{actuals=await fillActuals(query,now,fetcher);}
  catch(e){actualError=String(e?.message??"").replace(/[^A-Za-z0-9_]/g,"").slice(0,48)||"ACTUALS_FAILED";}
  const status=!events.length?"FAILED_"+(errors[0]??"NO_EVENTS"):actualError?"PARTIAL_"+actualError:errors.length?"PARTIAL_"+errors[0]:"ONLINE";
  await beat(status);
  return {ok:events.length>0,status,events:events.length,actuals,errors};
}

if(import.meta.url===`file://${process.argv[1]}`){
  const {CF_ACCOUNT_ID,CF_D1_DATABASE_ID,CF_API_TOKEN}=process.env;
  if(!CF_ACCOUNT_ID||!CF_D1_DATABASE_ID||!CF_API_TOKEN){console.error("Missing CF_ACCOUNT_ID, CF_D1_DATABASE_ID or CF_API_TOKEN");process.exit(2);}
  const result=await run({query:d1Client({accountId:CF_ACCOUNT_ID,databaseId:CF_D1_DATABASE_ID,token:CF_API_TOKEN})});
  console.log(JSON.stringify(result));
  process.exit(result.ok?0:1);
}
