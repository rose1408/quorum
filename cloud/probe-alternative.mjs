// Public documented API. Print only availability/quality summaries, never raw prices.
const base="https://biquote.io/api/";
async function get(path){const r=await fetch(base+path,{redirect:"error",signal:AbortSignal.timeout(12000)});if(!r.ok)throw Error("HTTP_"+r.status);return r.json()}
const now=Math.floor(Date.now()/1000);let failed=false;
for(const [symbol,interval,tf] of [["XAUUSD","5m",300],["XAUUSD","15m",900],["US30","5m",300]]){
try{
const meta=await get("symbols/"+symbol),p=await get(symbol+"/ohlc?interval="+interval+"&limit=200");
if(p.symbol!==symbol||p.interval!==interval||!Array.isArray(p.bars))throw Error("RESPONSE_IDENTITY");
const rows=p.bars.filter(b=>b.isOpen===false).map(b=>({epoch:Date.parse(b.openTime)/1000,ohlc:[b.open,b.high,b.low,b.close]})).sort((a,b)=>a.epoch-b.epoch);
const invalid=rows.filter((b,i)=>!Number.isSafeInteger(b.epoch)||b.epoch%tf||b.epoch+tf>now||i&&rows[i-1].epoch>=b.epoch||!b.ohlc.every(x=>typeof x==="number"&&Number.isFinite(x)&&x>0)||b.ohlc[1]<Math.max(b.ohlc[0],b.ohlc[3])||b.ohlc[2]>Math.min(b.ohlc[0],b.ohlc[3])).length;
let contiguous=rows.length?1:0;for(let i=rows.length-1;i>0&&rows[i].epoch-rows[i-1].epoch===tf;i--)contiguous++;
console.log(JSON.stringify({symbol,interval,metadata:{name:meta.name,description:meta.description,type:meta.type,source:meta.source,exchange:meta.exchange},bars:rows.length,invalid,contiguous,ageSeconds:rows.length?now-rows.at(-1).epoch-tf:null,fields:Object.keys(p.bars[0]||{})}));
if(invalid||!rows.length)failed=true;
}catch(e){console.log(JSON.stringify({symbol,interval,error:e.message}));failed=true;}
}
if(failed)process.exitCode=1;
