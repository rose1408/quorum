import test from "node:test";import assert from "node:assert/strict";import {readFileSync,readdirSync} from "node:fs";
const here=f=>new URL(f,import.meta.url);
// The fixed-rule signals (quorum_rule_signals) are observational. They must stay a display-only side channel: nothing that qualifies data,
// starts prospective paper tests, raises discovery alerts or crowns a champion may read them.
test("only the rule runner writes rule signals and only display code reads them",()=>{
  const allowed=new Set(["rule-runner.mjs","home.mjs","advisory.mjs","worker.mjs","lab.mjs"]);
  const offenders=readdirSync(here("./")).filter(f=>/\.(mjs|sql)$/.test(f)&&!/\.test\.mjs$/.test(f)&&!/^rules-schema/.test(f)).filter(f=>readFileSync(here("./"+f),"utf8").includes("quorum_rule_signals")&&!allowed.has(f));
  assert.deepEqual(offenders,[]);
  assert.equal(readFileSync(here("./lab.mjs"),"utf8").includes("quorum_rule_signals"),false,"the Lab (uploads, qualification, paper, alerts) never reads rule signals");
});
test("no Python module (lab runner, data qualification, paper testing, discovery, champions) touches rule signals",()=>{
  const dir=new URL("../quorum/",import.meta.url);
  for(const f of readdirSync(dir).filter(f=>f.endsWith(".py")))assert.equal(/quorum_rule_signals|quorum_rule_state/.test(readFileSync(new URL(f,dir),"utf8")),false,f);
});
test("every surface that shows rule signals labels them observational and unqualified",()=>{
  assert.match(readFileSync(here("./worker.mjs"),"utf8"),/classification:"OBSERVATIONAL_UNQUALIFIED"/);
  assert.match(readFileSync(here("./worker.mjs"),"utf8"),/OBSERVATIONAL SIGNALS ONLY/);
  assert.match(readFileSync(here("./home.mjs"),"utf8"),/classification:"OBSERVATIONAL_UNQUALIFIED"/);
});
