// Public documented API. Prints symbol availability only (names, bar counts, age), never raw prices.
const base="https://biquote.io/api/";
async function get(path){const r=await fetch(base+path,{redirect:"error",signal:AbortSignal.timeout(12000)});if(!r.ok)throw Error("HTTP_"+r.status);return r.json()}
try{const list=await get("symbols");const arr=Array.isArray(list)?list:list.symbols??Object.keys(list);console.log("SYMBOLS",JSON.stringify(arr.map(x=>typeof x==="string"?x:x.symbol??x.name).slice(0,400)))}catch(e){console.log("SYMBOLS_ERROR",e.message)}
const now=Math.floor(Date.now()/1000);
for(const symbol of ["USTEC","US100","NAS100","DE30","GER40","DAX","BTCUSD","XAGUSD","US30","XAUUSD"]){
 for(const [interval,tf] of [["5m",300],["15m",900]]){
  try{const p=await get(symbol+"/ohlc?interval="+interval+"&limit=200");
   const rows=(p.bars||[]).filter(b=>b.isOpen===false).map(b=>Date.parse(b.openTime)/1000).sort((a,b)=>a-b);
   let contiguous=rows.length?1:0;for(let i=rows.length-1;i>0&&rows[i]-rows[i-1]===tf;i--)contiguous++;
   console.log(JSON.stringify({symbol,interval,identity:p.symbol===symbol,bars:rows.length,contiguous,ageSeconds:rows.length?now-(rows.at(-1)+tf):null}))
  }catch(e){console.log(JSON.stringify({symbol,interval,error:e.message}))}
 }
}
