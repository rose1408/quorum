import test from "node:test";
import assert from "node:assert/strict";
import {parseDeriv,allowedFocus} from "./worker.mjs";
const row=epoch=>({epoch,open:"100",high:"102",low:"99",close:"101"});
const payload=(candles,symbol="stpRNG")=>({msg_type:"candles",req_id:1,echo_req:{ticks_history:symbol,granularity:300},candles});
test("Deriv excludes forming candles and validates identity",()=>{
  const result=parseDeriv(payload([row(600),row(900),row(1200)]),"stpRNG",1250,null,true);
  assert.deepEqual(result,{candles:[[600,100,102,99,101,null],[900,100,102,99,101,null]],gap:false});
  assert.throws(()=>parseDeriv(payload([row(600)]),"frxXAUUSD",1250),/PROVIDER_RESPONSE_INVALID/);
});
test("continuous gaps block; session gaps remain visible",()=>{
  assert.throws(()=>parseDeriv(payload([row(900)]),"stpRNG",1250,300,true),/HISTORY_GAP/);
  assert.equal(parseDeriv(payload([row(900)],"OTC_DJI"),"OTC_DJI",1250,300,false).gap,true);
});
test("OHLC and deduplication",()=>{
  assert.throws(()=>parseDeriv(payload([{...row(600),high:1}]),"stpRNG",1250),/INVALID_CANDLE/);
  assert.deepEqual(parseDeriv(payload([row(600),row(900)]),"stpRNG",1250,600,true).candles,[[900,100,102,99,101,null]]);
});

test("M15 validates its own granularity and candle boundaries",()=>{
  const p={...payload([row(900),row(1800),row(2700)],"frxXAUUSD"),echo_req:{ticks_history:"frxXAUUSD",granularity:900}};
  assert.deepEqual(parseDeriv(p,"frxXAUUSD",2800,null,false,900).candles,[[900,100,102,99,101,null],[1800,100,102,99,101,null]]);
  assert.throws(()=>parseDeriv(p,"frxXAUUSD",2800,null,false,300),/PROVIDER_RESPONSE_INVALID/);
  assert.equal(allowedFocus("XAUUSD",900),true);
  assert.equal(allowedFocus("US30",900),false);
  assert.equal(allowedFocus("STEP_INDEX",900),false);
  assert.equal(allowedFocus("BTCUSD",300),true);
  assert.equal(allowedFocus("BTCUSD",900),false);
  assert.equal(allowedFocus("ETHUSD",300),false);
});

test("session market leading off-grid history fragment is discarded, never rounded",()=>{
 const make=epochs=>({...payload(epochs.map(row),"frxXAUUSD"),echo_req:{ticks_history:"frxXAUUSD",granularity:900}});
 const p=make([644,900,1800,2700]);
 const out=parseDeriv(p,"frxXAUUSD",2800,null,false,900);
 assert.equal(out.excludedLeadingEpoch,644);
 assert.deepEqual(out.candles.map(x=>x[0]),[900,1800]);
 assert.throws(()=>parseDeriv(make([900,1544,1800]),"frxXAUUSD",2800,null,false,900),/INVALID_CANDLE/);
 assert.throws(()=>parseDeriv(make([644,900]),"frxXAUUSD",2800,null,true,900),/INVALID_CANDLE/);
 assert.throws(()=>parseDeriv(make([644]),"frxXAUUSD",2800,null,false,900),/INVALID_CANDLE/);
 const bad=make([644,900]);bad.candles[0].high=1;
 assert.throws(()=>parseDeriv(bad,"frxXAUUSD",2800,null,false,900),/INVALID_CANDLE/);
});
