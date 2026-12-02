import test from "node:test";
import assert from "node:assert/strict";
import worker from "./worker.mjs";
test("evolution status rejects unauthenticated requests before database access",async()=>{
 const response=await worker.fetch(new Request("https://example.test/api/evolution/status"),{}, {});
 assert.equal(response.status,403);
 assert.equal((await response.json()).error,"OWNER_AUTH_REQUIRED");
});
test("evolution status rejects writes",async()=>{
 const response=await worker.fetch(new Request("https://example.test/api/evolution/status",{method:"POST"}),{}, {});
 assert.equal(response.status,405);
});
