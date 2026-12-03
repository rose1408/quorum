import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import worker from "./worker.mjs";
import {buildSuggestions,explain,answerQuestion,advisoryData,nextMondayDipEntry,ADVISORY_PAGE} from "./advisory.mjs";

const ev=(id,market,verdict,extra={})=>({id,market,topic:id,title:"T "+id,verdict,summary:"S "+id,stats_json:'{"n":1}',caveats_json:'["caveat '+id+'"]',source:"src",...extra});
const EVIDENCE=["step_null","step_profile","gold_scalp","gold_news","gold_simple10","gold_horizon","gold_profile","us30_dip","us30_allday","us30_horizon","us30_profile","data_limits","news_pipeline","ustec_wed","de30_wed","indices_allday","btc_zone"]
  .map(id=>ev(id,id.startsWith("step")?"STEP_INDEX":id.startsWith("gold")?"XAUUSD":id.startsWith("us30")?"US30":id.startsWith("ustec")||id==="indices_allday"?"USTEC":id.startsWith("de30")?"DE30":id.startsWith("btc")?"BTCUSD":"ALL",["us30_dip","ustec_wed","de30_wed"].includes(id)?"CANDIDATE":"NO_EDGE"));
const ctx=(over={})=>({now:Date.UTC(2026,11,3,0,0,0)/1000,evidence:EVIDENCE,
  profiles:{XAUUSD:{median_bar_range_bps:10.56,year_range_bps:{2022:13,2023:10.7,2024:12.3,2025:16,2026:24}}},
  live:{XAUUSD:{last_close:4500},us30DipState:{status:"OUT_OF_WINDOW",bars:0,last_signal_epoch:null},seedDays:40},news:{total:40,withActual:0},...over});

test("the next Monday-dip entry is always a future Sunday 23:04 UTC (Monday 07:04 Manila)",()=>{
  for(const day of [1,2,3,6,7,8]){const now=Date.UTC(2026,11,day,12,0,0)/1000,t=nextMondayDipEntry(now),d=new Date(t*1000);
    assert.ok(t>now);assert.equal(d.getUTCDay(),0);assert.equal(d.getUTCHours(),23);assert.equal(d.getUTCMinutes(),4);}
  const exact=Date.UTC(2026,11,6,23,4,0)/1000;assert.ok(nextMondayDipEntry(exact)>exact,"never returns a time that already passed");
});

test("every suggestion links only to stored evidence and the Monday dip rules on US30, USTEC and DE30 are the only paper-trade candidates",()=>{
  const s=buildSuggestions(ctx());
  assert.deepEqual(s.filter(x=>x.action==="PAPER_TRADE").map(x=>x.market),["US30","USTEC","DE30"]);
  for(const x of s)for(const id of x.evidenceIds)assert.ok(EVIDENCE.some(e=>e.id===id),id);
  const vol=s.find(x=>x.id==="gold-size-by-volatility");assert.equal(vol.live.volRatio,1.8);assert.match(vol.summary,/\$/);
  assert.equal(s.find(x=>x.id==="us30-paper-dip").live.seeded,true);
});

test("an explanation carries why, evidence, caveats and what would change it, and survives missing evidence",()=>{
  const s=buildSuggestions(ctx()).find(x=>x.id==="us30-paper-dip"),x=explain(s,EVIDENCE);
  assert.ok(x.why.length>=2&&x.evidence.length===s.evidenceIds.length&&x.caveats.length&&x.wouldChange.length);
  assert.equal(x.evidence[0].verdictText,"Candidate (needs live evidence)");
  const none=explain(s,[]);assert.equal(none.evidence.length,0);assert.match(none.why[1],/No stored evidence/);
});

test("the explainer answers from stored evidence only, filters by market, and admits what it cannot answer",()=>{
  const a=answerQuestion("why not scalp gold on M5?","XAUUSD",EVIDENCE);
  assert.ok(a.matched.includes("gold_scalp"));assert.ok(a.answer[0].includes("No edge found"));assert.ok(a.caveats.length);
  const m=answerQuestion("is the monday dip worth it?","ALL",EVIDENCE);assert.deepEqual(m.matched.slice(0,1),["us30_dip"]);
  const filtered=answerQuestion("tell me about scalping and the monday dip","US30",EVIDENCE);assert.ok(!filtered.matched.includes("gold_scalp"));
  const cross=answerQuestion("why not scalp gold on M5?","US30",EVIDENCE);assert.ok(cross.matched.includes("gold_scalp"),"a named market beats the tab");
  const unnamed=answerQuestion("what about costs and spread?","US30",EVIDENCE);assert.ok(unnamed.matched.length>0);
  const unknown=answerQuestion("what is the weather","ALL",EVIDENCE);assert.deepEqual(unknown.matched,[]);assert.match(unknown.answer[0],/only explain what Quorum has stored/);assert.ok(unknown.topics.length);
  assert.equal(answerQuestion("x".repeat(5000),"ALL",EVIDENCE).question.length,300);
});

function fakeDb(rows){return {prepare:sql=>({bind:()=>({all:async()=>{for(const [re,res] of rows)if(re.test(sql))return {results:res};return {results:[]};}})})};}
test("advisoryData assembles six markets from the database and tolerates empty tables",async()=>{
  const full=await advisoryData(fakeDb([[/quorum_advisory_evidence/,EVIDENCE],[/quorum_market_profile/,[{symbol:"XAUUSD",timeframe_seconds:900,source:"MT5_EXPORT",period_start:"2018",period_end:"2026",profile_json:'{"median_bar_range_bps":10,"year_range_bps":{"2025":10,"2026":20},"hour_share_pct":{"13":8}}'}]],[/COUNT\(\*\) AS total/,[{total:40,withActual:2}]],[/COUNT\(\*\) AS n/,[{n:40}]]]),1796300000);
  assert.deepEqual(full.markets.map(m=>m.symbol),["STEP_INDEX","XAUUSD","US30","USTEC","DE30","BTCUSD"]);
  assert.equal(full.news.withActual,2);assert.ok(full.markets[1].profile);assert.equal(full.markets[0].profile,null);
  assert.ok(full.markets.every(m=>m.suggestions.length>=2&&m.suggestions.every(s=>s.explain)));
  const empty=await advisoryData(fakeDb([]),1796300000);assert.equal(empty.markets.length,6);assert.equal(empty.news.total,0);
});

test("advisory routes: page is served, data requires the owner, only GET",async()=>{
  const page=await worker.fetch(new Request("https://example.test/advisory"),{});assert.equal(page.status,200);
  assert.ok(page.headers.get("content-security-policy").includes("connect-src 'self'"));assert.ok((await page.text()).includes("Market advisory"));
  assert.equal((await worker.fetch(new Request("https://example.test/api/advisory"),{})).status,403);
  assert.equal((await worker.fetch(new Request("https://example.test/api/advisory/explain?q=x"),{})).status,403);
  assert.equal((await worker.fetch(new Request("https://example.test/advisory",{method:"POST"}),{})).status,405);
  const dash=await (await worker.fetch(new Request("https://example.test/dashboard"),{})).text();assert.ok(dash.includes('href="/advisory"'));
});

// Minimal DOM so the page script really runs: render all tabs, open a suggestion, ask a question.
class El{constructor(t){this.tag=t;this.children=[];this.attrs={};this.style={};this.dataset={};this.listeners={};this.hidden=false;this._t="";this.className="";this.value="";}
  set textContent(v){this._t=String(v);this.children=[];} get textContent(){return this._t+this.children.map(c=>c.textContent).join("");}
  append(...n){for(const x of n)this.children.push(typeof x==="string"?Object.assign(new El("#text"),{_t:x}):x);} replaceChildren(...n){this.children=[];this.append(...n);}
  setAttribute(k,v){this.attrs[k]=v;} addEventListener(e,f){this.listeners[e]=f;}}
test("the page script runs: renders every market, explanations, the live Monday-dip state and the explainer",async()=>{
  const byId={},ids=["sub","error","tabs","view","askform","q","answer"];ids.forEach(i=>byId[i]=new El(i));
  const doc={getElementById:i=>byId[i],createElement:t=>new El(t),createTextNode:t=>Object.assign(new El("#text"),{_t:t}),querySelectorAll:()=>[]};
  const data=await advisoryData(fakeDb([[/quorum_advisory_evidence/,EVIDENCE],[/quorum_market_profile/,[{symbol:"US30",timeframe_seconds:900,source:"MT5_EXPORT",period_start:"2018",period_end:"2026",profile_json:'{"median_bar_range_bps":9,"abs_return_ac1":0.4,"cost_to_median_range":0.066,"variance_ratio":{"48":0.83},"vr48_by_year":{"2025":0.79},"year_range_bps":{"2025":11},"hour_share_pct":{"14":8.5,"15":7}}'}]]]),1796300000);
  const calls=[];
  const fetch=async url=>{calls.push(url);return {ok:true,status:200,json:async()=>url.startsWith("/api/advisory/explain")?answerQuestion("monday dip","US30",EVIDENCE):data};};
  const sandbox={document:doc,fetch,location:{hash:"#US30"},encodeURIComponent,Intl,Date,Math,Number,String,Object,Array,JSON,Error};
  vm.runInNewContext(ADVISORY_PAGE.match(/<script>([\s\S]*)<\/script>/)[1],sandbox);
  await new Promise(r=>setTimeout(r,20));
  assert.equal(byId.error.textContent,"","no page error: "+byId.error.textContent);
  assert.equal(byId.tabs.children.length,6);
  const view=byId.view.textContent;assert.ok(view.includes("Paper-trade the Monday dip"));assert.ok(view.includes("Live state"));assert.ok(view.includes("Daily closes seeded from MT5 history: 0")||view.includes("seeded"));assert.ok(view.includes("How US30 behaves"));assert.ok(view.includes("What would change this"));
  byId.q.value="is the monday dip worth it?";await byId.askform.listeners.submit({preventDefault(){}});
  assert.ok(calls.some(u=>u.includes("/api/advisory/explain?q=is%20the%20monday")));assert.ok(byId.answer.textContent.includes("us30_dip"));
});
test("the page never injects HTML from data",()=>{assert.ok(!/innerHTML|insertAdjacentHTML|document\.write|eval\(/.test(ADVISORY_PAGE));});

import {computeLive,refreshLive} from "./advisory.mjs";
test("live conditions: regime compares the last day with the reference range",()=>{
  const now=1_800_000_000,rows=[];
  for(let i=0;i<600;i++){const e=now-(600-i)*300,wide=e>=now-86400;rows.push({epoch:e,open:100,high:100+(wide?0.3:0.1),low:100,close:100});}
  const out=computeLive(rows,now,300,null);
  assert.equal(out.status,"OK");assert.ok(out.range_ratio_24h>1.5);assert.equal(out.regime,"HIGH");
  assert.equal(computeLive(rows,now,300,30).regime,"NORMAL");
  assert.equal(computeLive(rows.slice(0,5),now,300).status,"INSUFFICIENT_DATA");
});
test("live refresh runs at most once an hour and stores statistics only",async()=>{
  const writes=[];
  const mk=last=>({prepare:sql=>({bind:(...p)=>({first:async()=>({t:last}),all:async()=>({results:[]}),run:async()=>{writes.push(sql.slice(0,24));}}),first:async()=>({t:last}),all:async()=>({results:[]})})});
  assert.equal(await refreshLive(mk(1_800_000_000-600),1_800_000_000),0);
  assert.equal(await refreshLive(mk(null),1_800_000_000),7);
  assert.equal(writes.length,7);
});
