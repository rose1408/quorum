import test from "node:test";
import assert from "node:assert/strict";
import {parseKraken} from "./worker.mjs";
const row=t=>[t,"10","11","9","10.5","10","3",5];
const payload=rows=>({error:[],result:{"BTC/USD":rows,last:1200}});
test("closed candles only and correct pair",()=>{
  assert.deepEqual(parseKraken(payload([row(600),row(900),row(1200)]),"BTC/USD",1250),[
    [600,10,11,9,10.5,3],[900,10,11,9,10.5,3]]);
  assert.throws(()=>parseKraken(payload([row(600)]),"ETH/USD",1250));
});
test("deduplicate and detect gap",()=>{
  assert.deepEqual(parseKraken(payload([row(600),row(900),row(1200)]),"BTC/USD",1250,600),
    [[900,10,11,9,10.5,3]]);
  assert.throws(()=>parseKraken(payload([row(900),row(1200)]),"BTC/USD",1250,300),/HISTORY_GAP/);
});
test("invalid OHLC and uncommitted candle excluded",()=>{
  const bad=row(600);bad[2]="1";
  assert.throws(()=>parseKraken(payload([bad,row(900)]),"BTC/USD",1000));
  assert.deepEqual(parseKraken(payload([row(600)]),"BTC/USD",1000),[]);
});
