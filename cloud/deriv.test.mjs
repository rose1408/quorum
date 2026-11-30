import test from "node:test";
import assert from "node:assert/strict";
import {parseDeriv} from "./worker.mjs";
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
