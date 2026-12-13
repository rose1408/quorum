import test from "node:test";import assert from "node:assert/strict";
import worker from "./worker.mjs";
const get=(p,env={})=>worker.fetch(new Request("https://example.test"+p),env);
test("default stays the home page; the flag makes /dashboard serve the unified app; fallbacks always serve the legacy pages",async()=>{
  const home=await (await get("/dashboard/home")).text(),def=await (await get("/dashboard")).text(),flagged=await (await get("/dashboard",{QUORUM_DEFAULT_DASHBOARD:"app"})).text(),other=await (await get("/dashboard",{QUORUM_DEFAULT_DASHBOARD:"yes"})).text();
  assert.equal(def,home,"unset flag keeps the home page");assert.equal(other,home,"any value other than 'app' keeps the home page");
  assert.ok(flagged.includes('id="nav"')&&flagged.includes("Skip to content")&&flagged!==home,"flag serves the unified app");
  assert.equal(await (await get("/dashboard/home",{QUORUM_DEFAULT_DASHBOARD:"app"})).text(),home,"/dashboard/home is always the legacy page");
  const classic=await get("/dashboard/classic",{QUORUM_DEFAULT_DASHBOARD:"app"});assert.equal(classic.status,200);assert.ok((await classic.text()).includes("Research Cloud"));
  const r=await get("/dashboard",{QUORUM_DEFAULT_DASHBOARD:"app"});assert.match(r.headers.get("Content-Security-Policy"),/form-action 'none'/);assert.equal(r.headers.get("Cache-Control"),"no-store");
});
test("System tab links to every legacy dashboard",async()=>{
  const html=await (await get("/app")).text().catch(()=>"");
  const {APP_PAGE}=await import("./app.mjs");
  for(const h of ["/dashboard/home","/dashboard/classic","/advisory","/lab","Previous dashboards"])assert.ok(APP_PAGE.includes(h),h);
});
