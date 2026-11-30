import test from "node:test";
import assert from "node:assert/strict";
import {derivRequest} from "./worker.mjs";
class FakeSocket extends EventTarget {
 constructor(url){super();assert.equal(url,"wss://api.derivws.com/trading/v1/options/ws/public");queueMicrotask(()=>this.dispatchEvent(new Event("open")));}
 send(raw){const q=JSON.parse(raw);assert.equal(q.ticks_history,"stpRNG");assert.equal(q.granularity,300);assert.equal(q.req_id,1);queueMicrotask(()=>this.dispatchEvent(new MessageEvent("message",{data:JSON.stringify({req_id:1,msg_type:"candles",candles:[]})})))}
 close(){this.closed=true;}
}
test("public socket sends history request only after open",async()=>{
 const p=await derivRequest("stpRNG",300,FakeSocket,100);
 assert.equal(p.msg_type,"candles");
});
test("provider errors retain safe code",async()=>{
 class Bad extends FakeSocket{send(){queueMicrotask(()=>this.dispatchEvent(new MessageEvent("message",{data:JSON.stringify({error:{code:"InvalidSymbol",message:"not available"}})})))}}
 await assert.rejects(derivRequest("stpRNG",300,Bad,100),/DERIV_API_InvalidSymbol/);
});
test("connection errors are distinguishable",async()=>{
 class Fail extends EventTarget{constructor(){super();queueMicrotask(()=>this.dispatchEvent(new Event("error")))}close(){}}
 await assert.rejects(derivRequest("stpRNG",300,Fail,100),/DERIV_CONNECT_ERROR/);
});
test("constructor and JSON errors have bounded diagnostic labels",async()=>{
 class Fail {constructor(){throw new TypeError("internal detail")}}
 await assert.rejects(derivRequest("stpRNG",300,Fail,100),/DERIV_SOCKET_INIT_FAILED/);
 class Bad extends FakeSocket{send(){queueMicrotask(()=>this.dispatchEvent(new MessageEvent("message",{data:"bad json"})))}}
 await assert.rejects(derivRequest("stpRNG",300,Bad,100),/DERIV_JSON_INVALID/);
});
