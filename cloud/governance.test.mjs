import test from "node:test";import assert from "node:assert/strict";import {readFileSync} from "node:fs";import {DatabaseSync} from "node:sqlite";
import {specFingerprint,registerHypothesis,promotionGate,mode} from "./governance.mjs";
const d1=raw=>({prepare:sql=>{const mk=p=>({bind:(...q)=>mk(q),first:async()=>raw.prepare(sql).get(...p)??null,all:async()=>({results:raw.prepare(sql).all(...p)}),run:async()=>raw.prepare(sql).run(...p)});return mk([]);}});
const schema=()=>readFileSync(new URL("./governance-schema.sql",import.meta.url),"utf8");
const states="CREATE TABLE rl_states(seq INTEGER PRIMARY KEY AUTOINCREMENT,artifact_id TEXT,root_id TEXT,state TEXT,at INTEGER,evidence TEXT)";
const K={symbol:"XAUUSD",provider:"P",timeframe:300};
test("the fingerprint equals the Python implementation (cross-language vector)",async()=>{
  assert.equal(await specFingerprint({b:2,a:[1,"x",null,true,1.5]},{symbol:"X",provider:"P",timeframe:300,settings:{z:1}}),"7b2e39d590eea271235dc078bc2939a314f5d0ac6936c1875b394e15beb2ce50");
});
test("unmigrated: promotion FAILS CLOSED, registration never throws",async()=>{
  const db=d1(new DatabaseSync(":memory:"));
  assert.equal(await mode(db),"UNMIGRATED");
  assert.equal((await registerHypothesis(db,{engine:"v8",artifactId:"a",spec:{f:1},...K,now:1})).ok,false);
  const g=await promotionGate(db,{artifactId:"a"});assert.equal(g.allowed,false);assert.equal(g.code,"GOVERNANCE_NOT_INITIALISED");
});
test("a hypothesis relocated between engines shares lineage; different spec, provider or timeframe stays independent",async()=>{
  const raw=new DatabaseSync(":memory:");raw.exec(schema());raw.exec(states);const db=d1(raw);
  const a=await registerHypothesis(db,{engine:"rule_runner",artifactId:"a".repeat(64),spec:{fam:"dip",n:20},...K,now:1});
  const b=await registerHypothesis(db,{engine:"v12",artifactId:"b".repeat(64),spec:{n:20,fam:"dip"},...K,now:2});
  assert.equal(a.relation,"NEW");assert.equal(b.relation,"SEMANTIC_MATCH");assert.equal(b.lineage_root,a.lineage_root);assert.equal(b.engine,"v12");
  for(const [i,over] of [[0,{spec:{fam:"dip",n:21}}],[1,{provider:"Q"}],[2,{timeframe:900}]]){
    const c=await registerHypothesis(db,{engine:"v8",artifactId:String(i+1).repeat(64),spec:{fam:"dip",n:20},...K,...over,now:3});
    assert.equal(c.relation,"NEW");assert.notEqual(c.lineage_root,a.lineage_root);}
});
test("promotion is enforced: unregistered, rejected lineage and corrupt registry are refused; clean lineage passes",async()=>{
  const raw=new DatabaseSync(":memory:");raw.exec(schema());raw.exec(states);const db=d1(raw);
  const ids=["a","b","c"].map(x=>x.repeat(64));
  assert.equal((await promotionGate(db,{artifactId:ids[0]})).code,"NOT_REGISTERED");
  const a=await registerHypothesis(db,{engine:"v8",artifactId:ids[0],spec:{f:1},...K,now:1});
  assert.equal((await promotionGate(db,{artifactId:ids[0]})).allowed,true);
  await registerHypothesis(db,{engine:"rule_runner",artifactId:ids[1],spec:{f:1},...K,now:2});
  raw.prepare("INSERT INTO rl_states(artifact_id,root_id,state,at,evidence) VALUES (?,?,?,?,?)").run(ids[1],a.lineage_root,"REJECTED",3,"{}");
  assert.equal((await promotionGate(db,{artifactId:ids[0]})).code,"LINEAGE_HAS_REJECTION");
  await registerHypothesis(db,{engine:"v8",artifactId:ids[2],spec:{f:2},...K,now:4});
  raw.exec("DROP TRIGGER rl_identity_no_update");   // out-of-band tampering simulation: the append-only trigger would otherwise refuse it
  raw.exec("UPDATE rl_identity SET relation='???' WHERE artifact_id='"+ids[2]+"'");
  assert.equal((await promotionGate(db,{artifactId:ids[2]})).code,"REGISTRY_CORRUPT");
});
test("a registry read failure after migration fails closed for promotion but never throws from registration",async()=>{
  const raw=new DatabaseSync(":memory:");raw.exec(schema());const db=d1(raw);
  const broken={prepare:sql=>{if(/FROM rl_identity WHERE artifact_id/.test(sql))throw new Error("D1 down");return db.prepare(sql);}};
  assert.equal((await promotionGate(broken,{artifactId:"a"})).allowed,false);
  const bad={prepare:()=>{throw new Error("D1 down");}};
  assert.equal((await registerHypothesis(bad,{engine:"v8",artifactId:"a",spec:{},...K,now:1})).ok,false);
  assert.equal((await promotionGate(bad,{artifactId:"a"})).code,"GOVERNANCE_UNAVAILABLE");
});
test("concurrent registrations of one specification from different engines elect one lineage",async()=>{
  const raw=new DatabaseSync(":memory:");raw.exec(schema());const db=d1(raw);
  const rs=await Promise.all(["v8","v12","rule_runner","vta"].map((e,i)=>registerHypothesis(db,{engine:e,artifactId:String(i).repeat(64),spec:{f:1},...K,now:i})));
  assert.equal(new Set(rs.map(r=>r.lineage_root)).size,1);
});
