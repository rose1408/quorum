import test from "node:test";
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {readFileSync,mkdtempSync,existsSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";

const here=p=>new URL(p,import.meta.url);
function build(){
  const dir=mkdtempSync(join(tmpdir(),"quorum-bundle-")),out=join(dir,"worker.single.mjs");
  execFileSync(process.execPath,[here("./build-single.mjs").pathname],{env:{...process.env,QUORUM_BUNDLE_OUT:out}});
  return readFileSync(out,"utf8");
}

test("the generated single-file Worker is exactly what the modules build (detects a stale committed bundle)",()=>{
  const committed=readFileSync(here("./dist/worker.single.mjs"),"utf8");
  assert.equal(build(),committed,"cloud/dist/worker.single.mjs is stale: run `node cloud/build-single.mjs` and commit the result");
});

test("the bundle build is deterministic",()=>{assert.equal(build(),build());});

test("the bundle's only external modules are the three that must be deployed alongside it, and they exist",()=>{
  // dist/worker.single.mjs inlines most modules but NOT these; a deploy that uploads the bundle alone breaks the Worker.
  const code=readFileSync(here("./dist/worker.single.mjs"),"utf8");
  const imports=[...code.matchAll(/^import .* from "\.\/([^"]+)";/gm)].map(m=>m[1]).sort();
  assert.deepEqual(imports,["ctrader.mjs","research-v12.mjs","v12-acceptance.mjs"]);
  for(const f of imports)assert.ok(existsSync(here("./"+f)),f+" must exist in cloud/");
  assert.match(code,/export default\s*\{/);assert.match(code,/async scheduled\(/);
});

test("retired markets are not wired into the live bundle",()=>{
  const code=readFileSync(here("./dist/worker.single.mjs"),"utf8");
  assert.equal(/\b(USTEC|DE30)\b/.test(code.replace(/\/\/[^\n]*/g,"")),false);
});

test("the Deriv collector restart is its own job so a lost runner cannot break the chain",()=>{
  const wf=readFileSync(here("../.github/workflows/deriv-collector.yml"),"utf8");
  assert.match(wf,/^  restart:\n    needs: collect\n    if: always\(\)/m);
  assert.match(wf,/cancel-in-progress: false/);
  const collect=wf.slice(wf.indexOf("  collect:"),wf.indexOf("  restart:"));
  assert.equal(/gh workflow run/.test(collect),false,"the collect job must not be the only thing that restarts the chain");
  assert.ok(existsSync(here("../.github/workflows/deriv-collector.yml")));
});

test("every production migration shipped with the Worker is additive and idempotent",async()=>{
  const {DatabaseSync}=await import("node:sqlite");
  for(const f of ["read-budget-schema.sql"]){
    const sql=readFileSync(here("./"+f),"utf8"),code=sql.replace(/--[^\n]*/g,"");
    const statements=code.split(";").map(x=>x.trim()).filter(Boolean);
    assert.ok(statements.length>0);
    for(const st of statements)assert.match(st,/^(CREATE TABLE IF NOT EXISTS|CREATE INDEX IF NOT EXISTS)\b/i,f+": only additive statements allowed");
    assert.equal(/\b(DROP|DELETE|UPDATE|ALTER|REPLACE)\b/i.test(code),false);
    const db=new DatabaseSync(":memory:");db.exec(sql);db.exec(sql);db.close(); // running it twice must be harmless
  }
});
