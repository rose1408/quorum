import test from "node:test";
import assert from "node:assert/strict";
import worker,{signalAt,simulateWindow,chooseCandidate,validWindow,ownerAuthorized} from "./worker.mjs";
const bars=Array.from({length:90},(_,i)=>({epoch:(i+1)*300,open:100+i,high:102+i,low:99+i,close:101+i}));
test("strictly contiguous windows",()=>{assert.equal(validWindow(bars,300),true);assert.equal(validWindow(bars.filter((_,i)=>i!==30),300),false)});
test("signals ignore later candles",()=>{const a=signalAt(bars,30,"trend");const b=signalAt(bars.slice(0,31),30,"trend");assert.deepEqual(a,b)});
test("costs applied, trades use next open, bounded virtual accounts",()=>{const r=simulateWindow(bars,30,46,"trend");assert.ok(r.closed>0);assert.equal(r.trades[0].entry,bars[30].open);assert.ok(r.trades[0].netR<1);assert.ok(r.equity>0)});
test("training choice independent of holdout",()=>{const a=chooseCandidate(bars);const altered=bars.map((b,i)=>i<74?b:{...b,close:b.low});const c=chooseCandidate(altered);assert.equal(a.adaptive?.family,c.adaptive?.family);assert.equal(a.control?.family,c.control?.family)});
test("private endpoint fails closed",async()=>{assert.equal(await ownerAuthorized(new Request("https://example.com"),{}),false);const r=await worker.fetch(new Request("https://example.com/api/research"),{});assert.equal(r.status,403)});
