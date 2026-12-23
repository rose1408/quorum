import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import {homeData,HOME_PAGE} from "./home.mjs";
import {STRATEGIES,strategyPine,PINE} from "./strategies.mjs";
import worker from "./worker.mjs";

const NOW=1796300000;
function fakeDb(rows){return {prepare:sql=>({bind:()=>({all:async()=>{for(const [re,res] of rows)if(re.test(sql))return {results:res};return {results:[]};}})})};}
const ADV={markets:[{symbol:"US30",stance:"ONE_CANDIDATE",headline:"One candidate",live:[{timeframe_seconds:300,status:"OK",regime:"NORMAL",range_ratio_24h:0.8,change_24h_pct:0.3,reference:"stored week",stored_bars_24h:275,expected_bars_24h:288}]},{symbol:"XAUUSD",stance:"NO_EDGE",headline:"none",live:[]},{symbol:"STEP_INDEX",stance:"NO_EDGE",headline:"none",live:[]}],
  evidence:[{id:"us30_dip",title:"US30 Monday dip",verdict:"CANDIDATE",summary:"+0.36% per trade"}],news:{total:40,withActual:1,upcoming:[{title:"Non-Farm Employment Change",release_at:NOW+3600,forecast_text:"92K",previous_text:"165K",actual_text:null}]}};
const DB=()=>fakeDb([[/SELECT \(SELECT MIN\(epoch\)/,[{first:NOW-300*899,last:NOW-300}]],[/ORDER BY epoch DESC LIMIT 1/,[{close:51129.95}]],[/quorum_rule_state/,[{rule:"us30_weekly_dip",status:"OUT_OF_WINDOW",bars:0,last_epoch:NOW-300,last_signal_epoch:null}]],[/quorum_workers/,[{worker_id:"cloud-market-collector",status:"ONLINE",heartbeat_at:NOW-60}]],[/quorum_system_events/,[{event_type:"CANDLE_GAP",component:"x",severity:"WARNING",created_at:NOW-100}]]]);

test("every market has researched strategies and exactly the US30 Monday-dip candidate are flagged",async()=>{
  const d=await homeData(DB(),NOW,STRATEGIES,ADV);
  assert.equal(d.markets.length,4);
  const us=d.markets.find(m=>m.symbol==="US30"),gold=d.markets.find(m=>m.symbol==="XAUUSD"),step=d.markets.find(m=>m.symbol==="STEP_INDEX");
  assert.equal(us.candidates,1);assert.equal(gold.candidates,0);assert.equal(step.candidates,0);
  assert.ok(gold.researched>=2&&step.researched>=1);assert.equal(gold.watch,4);  // overnight drift + the three VTA paper tests
  assert.equal(us.price,51129.95);assert.equal(us.fresh,true);
  const dip=d.strategies.find(s=>s.id==="us30_weekly_dip");
  assert.equal(dip.pine,"/api/strategy/us30_weekly_dip.pine");assert.equal(dip.live.state.status,"OUT_OF_WINDOW");assert.equal(dip.evidence[0].id,"us30_dip");
  assert.ok(d.next.mondayDipEntry>NOW);assert.equal(new Date(d.next.mondayDipEntry*1000).getUTCDay(),0);assert.equal(new Date(d.next.mondayDipEntry*1000).getUTCHours(),23);
  assert.equal(d.health.warnings24h,1);assert.equal(d.health.workersOnline,1);assert.equal(d.workers[0].group,"active");
});
test("degrades to an empty but valid answer when tables are missing",async()=>{
  const d=await homeData(fakeDb([]),NOW,STRATEGIES,null);assert.equal(d.markets.length,4);assert.equal(d.workers.length,0);
});
test("pine scripts cover the two US30 rules with the exact rule numbers",()=>{
  assert.ok(strategyPine("us30_weekly_dip").text.includes("maDays   = input.int(25")&&strategyPine("us30_weekly_dip").text.includes("4 * 60 + 55"));
  assert.ok(strategyPine("us30_all_day_long").text.includes("7 * 60 + 5")&&strategyPine("us30_all_day_long").text.includes("5 * 60 + 50"));
  assert.equal(strategyPine("constructor"),null);assert.equal(strategyPine("__proto__"),null);assert.equal(strategyPine("xau_fusion"),null);
  for(const k of Object.keys(PINE))assert.ok(PINE[k].text.startsWith("//@version=5"));
});
test("strategy statuses are honest: only the US30 Monday-dip rule is a candidate",()=>{
  assert.deepEqual(STRATEGIES.filter(s=>s.status==="CANDIDATE").map(s=>s.id),["us30_weekly_dip"]);
  for(const s of STRATEGIES){assert.ok(s.demo.length&&s.caveats.length&&s.rules.entry);}
});

class El{constructor(t){this.tag=t;this.children=[];this.attrs={};this.dataset={};this.listeners={};this.hidden=false;this._t="";this.className="";}
  set textContent(v){this._t=String(v);this.children=[];} get textContent(){return this._t+this.children.map(c=>c.textContent).join("");}
  append(...n){for(const x of n)this.children.push(typeof x==="string"?Object.assign(new El("#text"),{_t:x}):x);} replaceChildren(...n){this.children=[];this._t="";this.append(...n);}
  setAttribute(k,v){this.attrs[k]=v;} addEventListener(e,f){this.listeners[e]=f;}}
test("the page script runs: matrix, per-market strategy cards, rules, demo steps and downloads",async()=>{
  const byId={};["sub","error","top","tabs","view","foot","refresh"].forEach(i=>byId[i]=new El(i));
  const doc={hidden:false,addEventListener(){},getElementById:i=>byId[i],createElement:t=>new El(t)};
  const data=await homeData(DB(),NOW,STRATEGIES,ADV);
  const fetch=async()=>({ok:true,status:200,json:async()=>data});
  const sandbox={document:doc,fetch,location:{hash:"#US30"},history:{replaceState(){}},navigator:{clipboard:{writeText:async()=>{}}},setTimeout,setInterval:()=>0,Intl,Date,Math,Number,String,Object,Array,JSON,Error};
  vm.runInNewContext(HOME_PAGE.match(/<script>([\s\S]*)<\/script>/)[1],sandbox);
  await new Promise(r=>setTimeout(r,30));
  assert.equal(byId.error.textContent,"","no page error: "+byId.error.textContent);
  const top=byId.top.textContent;assert.ok(top.includes("Has Quorum researched a strategy for this pair?"));assert.ok(top.includes("Yes: script and steps on the card"));assert.ok(top.includes("Nothing to run: no rule worth testing"));assert.ok(top.includes("Manual forward test only"));assert.ok(top.includes("4 ideas to watch"));
  assert.equal(byId.tabs.children.length,4);
  const view=byId.view.textContent;assert.ok(view.includes("Monday dip"));assert.ok(view.includes("How to test it on a demo account"));assert.ok(view.includes("Download TradingView script"));assert.ok(view.includes("Next entry window opens"));assert.ok(view.includes("OUT OF WINDOW"));assert.ok(view.includes("Non-Farm Employment Change"));
  assert.ok(byId.foot.textContent.includes("System health"));
});
test("the page never injects HTML from data",()=>{assert.ok(!/innerHTML|insertAdjacentHTML|document\.write|eval\(/.test(HOME_PAGE));});
test("the home API and pine downloads require owner auth and serve text",async()=>{
  assert.equal((await worker.fetch(new Request("https://example.test/api/home"),{})).status,403);
  assert.equal((await worker.fetch(new Request("https://example.test/api/strategy/us30_weekly_dip.pine"),{})).status,403);
  const page=await worker.fetch(new Request("https://example.test/dashboard"),{});assert.equal(page.status,200);const html=await page.text();assert.ok(html.includes("What Quorum knows"));assert.ok(html.includes("/dashboard/classic"));
});
