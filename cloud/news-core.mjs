// Economic calendar collector core (no imports, so the Worker can inline it): release time, consensus (forecast) and official actual, stored in the Quorum D1 database.
// Runs on GitHub Actions. Read-only public data, no accounts. Needs CF_ACCOUNT_ID, CF_D1_DATABASE_ID, CF_API_TOKEN.
// Consensus and release time come from the public weekly calendar feed (it publishes no actuals).
// Actuals come from the US Bureau of Labor Statistics public API for the releases that move gold and US30 most.
// Federal Funds Rate, PCE, jobless claims and JOLTS come from the public FRED CSV download.
// Other releases keep a NULL actual: unsourced is stored as unsourced, never guessed.

export const FEEDS=["https://nfs.faireconomy.media/ff_calendar_thisweek.json","https://nfs.faireconomy.media/ff_calendar_nextweek.json"];
export const BLS_URL="https://api.bls.gov/publicAPI/v1/timeseries/data/";
const DEFAULT_WORKER="github-news-collector";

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
    [now,now-4*86400])).filter(e=>BLS_MAP[e.title]&&(now-e.release_at<10800||(new Date(now*1000).getUTCHours()===23&&now%3600<900))); // BLS v1 allows 25 calls a day: poll 3 hours after a release, then once a day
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

// Actuals for releases BLS does not publish, from the public FRED CSV download (no key, no account).
export const FRED_MAP={
  "Federal Funds Rate":{series:"DFEDTARU",kind:"rate_next_day",unit:"%"},
  "Core PCE Price Index m/m":{series:"PCEPILFE",kind:"mm",unit:"%"},
  "PCE Price Index m/m":{series:"PCEPI",kind:"mm",unit:"%"},
  "Unemployment Claims":{series:"ICSA",kind:"weekly_k",unit:"K"},
  "JOLTS Job Openings":{series:"JTSJOL",kind:"jolts_m",unit:"M"},
};
export const FRED_URL="https://fred.stlouisfed.org/graph/fredgraph.csv";

export function parseFredCsv(text){
  const m=new Map();
  for(const line of String(text??"").split(/\r?\n/).slice(1)){
    const [d,v]=line.split(",");const n=Number(v);
    if(/^\d{4}-\d{2}-\d{2}$/.test(d??"")&&v!==""&&v!=="."&&Number.isFinite(n))m.set(d,n);
  }
  return m;
}
const ymd=t=>new Date(t*1000).toISOString().slice(0,10);
const monthKey=(y,m)=>{while(m<1){m+=12;y--;}return `${y}-${String(m).padStart(2,"0")}-01`;};

// Returns null until FRED has published the observation the release reports.
export function computeFredActual(rule,obs,release){
  const d=new Date(release*1000),y=d.getUTCFullYear(),mo=d.getUTCMonth()+1;
  if(rule.kind==="rate_next_day"){const v=obs.get(ymd(release+86400));return v===undefined?null:{num:v,text:`${v.toFixed(2)}%`};}
  if(rule.kind==="weekly_k"){const v=obs.get(ymd(release-5*86400));return v===undefined?null:{num:Math.round(v/1000),text:`${Math.round(v/1000)}K`};}
  if(rule.kind==="jolts_m"){const v=obs.get(monthKey(y,mo-2));return v===undefined?null:{num:Math.round(v/10)/100,text:`${(v/1000).toFixed(2)}M`};}
  if(rule.kind==="mm"){
    const cur=obs.get(monthKey(y,mo-1)),prev=obs.get(monthKey(y,mo-2));
    if(cur===undefined||!prev)return null;
    const num=Math.round((cur/prev-1)*1000)/10;return {num,text:`${num}%`};
  }
  return null;
}

export async function fetchFred(seriesId,sinceDate,fetcher=globalThis.fetch){
  const r=await fetcher(`${FRED_URL}?id=${encodeURIComponent(seriesId)}&cosd=${sinceDate}`,{headers:{"User-Agent":"quorum-research-collector (read-only public data)"}});
  if(!r.ok)throw Error("FRED_HTTP_"+r.status);
  return parseFredCsv(await r.text());
}

// Polled in the first cycle of each hour: FRED publishes some hours after the release.
export async function fillFredActuals(query,now,fetcher){
  if(now%3600>=900)return {filled:0,checked:0};
  const pending=(await query(
    "SELECT event_key,title,release_at FROM quorum_news_events WHERE country='USD' AND actual_text IS NULL AND release_at<=? AND release_at>=?",
    [now-600,now-3*86400])).filter(e=>FRED_MAP[e.title]);
  if(!pending.length)return {filled:0,checked:0};
  const since=ymd(now-120*86400),cache={};
  let filled=0;
  for(const e of pending){
    const rule=FRED_MAP[e.title];
    cache[rule.series]??=await fetchFred(rule.series,since,fetcher);
    const a=computeFredActual(rule,cache[rule.series],e.release_at);
    if(!a)continue;
    await query("UPDATE quorum_news_events SET actual_text=?,actual_num=?,actual_source='FRED',actual_observed_at=? WHERE event_key=? AND actual_text IS NULL",[a.text,a.num,now,e.event_key]);
    filled++;
  }
  return {filled,checked:pending.length};
}

export async function run({query,now=Math.floor(Date.now()/1000),fetcher=globalThis.fetch,workerId=DEFAULT_WORKER}){
  const beat=status=>query("INSERT INTO quorum_workers(worker_id,worker_type,status,heartbeat_at) VALUES (?,?,?,?) ON CONFLICT(worker_id) DO UPDATE SET status=excluded.status,heartbeat_at=excluded.heartbeat_at",[workerId,"collector",status,now]);
  const {events,errors}=await fetchFeeds(fetcher);
  if(events.length){
    try{await storeEvents(query,events,now);}
    catch(e){
      // Record the failure with a safe status and diagnostics instead of an unexplained crash. Heartbeat may itself fail (same D1 outage).
      const code=String(e?.message??"").replace(/[^A-Za-z0-9_]/g,"").slice(0,48)||"STORE_FAILED";
      try{await beat("FAILED_"+code);}catch{}
      return {ok:false,status:"FAILED_"+code,events:events.length,actuals:{filled:0,checked:0},errors,detail:e?.detail??null,d1Status:e?.status??null,d1Code:e?.code??null};
    }
  }
  let actuals={filled:0,checked:0},actualError=null;
  const clean=e=>String(e?.message??"").replace(/[^A-Za-z0-9_]/g,"").slice(0,48)||"ACTUALS_FAILED";
  try{actuals=await fillActuals(query,now,fetcher);}catch(e){actualError=clean(e);}
  try{const f=await fillFredActuals(query,now,fetcher);actuals={filled:actuals.filled+f.filled,checked:actuals.checked+f.checked};}
  catch(e){actualError??=clean(e);}
  const status=!events.length?"FAILED_"+(errors[0]??"NO_EVENTS"):actualError?"PARTIAL_"+actualError:errors.length?"PARTIAL_"+errors[0]:"ONLINE";
  await beat(status);
  return {ok:events.length>0,status,events:events.length,actuals,errors};
}
