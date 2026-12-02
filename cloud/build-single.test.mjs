import test from "node:test";import assert from "node:assert/strict";import {execFileSync} from "node:child_process";import {readFileSync,copyFileSync,rmSync} from "node:fs";
test("the single-file worker builds, loads, and has every rule inlined with no leftover module imports",async()=>{
  execFileSync(process.execPath,[new URL("./build-single.mjs",import.meta.url).pathname]);
  const src=readFileSync(new URL("./dist/worker.single.mjs",import.meta.url),"utf8");
  for(const gone of ["rules","stepq","us30","rule-runner"])assert.ok(!src.includes('from "./'+gone+'.mjs"'),gone+" import left behind");
  for(const rule of ["xau_fusion","step_q","us30_weekly_dip","us30_all_day_long"])assert.ok(src.includes('rule:"'+rule+'"'),rule+" missing");
  const probe=new URL("./_single_probe.mjs",import.meta.url);copyFileSync(new URL("./dist/worker.single.mjs",import.meta.url),probe);
  try{const m=await import(probe.href);assert.equal(typeof m.default.scheduled,"function");assert.equal(typeof m.default.fetch,"function");}finally{rmSync(probe);}
});
