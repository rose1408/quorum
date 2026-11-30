import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import worker from "./worker.mjs";
test("eight dashboard pages and syntactically valid embedded script",async()=>{const r=await worker.fetch(new Request("https://example.test/dashboard"),{});assert.equal(r.status,200);const html=await r.text();for(const p of ["overview","markets","agents","strategy","learning","portfolio","risk","health"])assert.ok(html.includes('id="page-'+p+'"'));assert.ok(html.includes("REAL ORDERS DISABLED"));assert.ok(html.includes("Owner authentication required"));const script=html.match(/<script>([\s\S]*)<\/script>/)[1];new vm.Script(script);assert.ok(r.headers.get("content-security-policy").includes("connect-src 'self'"));});
test("private research refuses unauthenticated requests",async()=>{const r=await worker.fetch(new Request("https://example.test/api/research"),{});assert.equal(r.status,403)});
