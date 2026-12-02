import {derivRequest,historicalPage} from "./worker.mjs";
let failed=false;
for(const [symbol,tf] of [["stpRNG",300],["frxXAUUSD",900],["OTC_DJI",300],["frxXAUUSD",300]]){
 const end=Math.floor(Date.now()/1000/tf)*tf-24*tf-1;
 try{const p=await derivRequest(symbol,tf,globalThis.WebSocket,12000,end),rows=historicalPage(p,symbol,tf,end,symbol==="stpRNG");console.log(JSON.stringify({symbol,tf,status:"HISTORICAL_PARSED",end,closed:rows.length,first:rows[0][0],last:rows.at(-1)[0]}));}
 catch(e){failed=true;console.log(JSON.stringify({symbol,tf,status:e.message}));}
}
if(failed)process.exitCode=1;
