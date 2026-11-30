import test from "node:test";
import assert from "node:assert/strict";
import {marketAnalysis,retryDelay} from "./worker.mjs";
test("collector backoff bounded and rate limit stronger",()=>{assert.equal(retryDelay(0,"ONLINE"),0);assert.equal(retryDelay(1,"DERIV_CONNECT_ERROR"),60);assert.equal(retryDelay(1,"DERIV_API_RateLimit"),120);assert.equal(retryDelay(99,"DERIV_API_RateLimit"),900)});
test("technical measures use contiguous validated bars only",()=>{const rows=Array.from({length:30},(_,i)=>({epoch:(i+1)*300,open:100+i,high:102+i,low:99+i,close:101+i}));const a=marketAnalysis(rows,300);assert.equal(a.status,"MEASURED_CLOSED_BARS");assert.equal(a.close,130);assert.equal(a.atr14,3);assert.equal(a.alignment,"BULLISH");assert.equal(marketAnalysis(rows.filter((_,i)=>i!==15),300).status,"INSUFFICIENT_CONTIGUOUS_HISTORY")});
