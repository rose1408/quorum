import test from "node:test";
import assert from "node:assert/strict";
import {DatabaseSync} from "node:sqlite";
import {readFileSync} from "node:fs";
import {meteredDb,budgetLevel,budgetDay,readBudgetLevel,recordReads,READ_BUDGET} from "./worker.mjs";

// Minimal D1-shaped wrapper over node:sqlite that reports meta like D1 (rows_read approximated by rows returned/changed).
function d1(raw){
  const stmt=sql=>{let params=[];const o={bind:(...p)=>{params=p;return o;},
    all:async()=>{const rows=raw.prepare(sql).all(...params);return {results:rows,meta:{rows_read:rows.length+10,rows_written:0}};},
    run:async()=>{const r=raw.prepare(sql).run(...params);return {results:[],meta:{rows_read:1,rows_written:Number(r.changes)}};},
    first:async()=>raw.prepare(sql).get(...params)??null};return o;};
  return {prepare:stmt,batch:async list=>{const out=[];for(const s of list)out.push(await s.run());return out;}};
}
const setup=()=>{const raw=new DatabaseSync(":memory:");raw.exec(readFileSync(new URL("./read-budget-schema.sql",import.meta.url),"utf8"));raw.exec("CREATE TABLE t(a INTEGER,b TEXT)");raw.exec("INSERT INTO t VALUES (1,'x'),(2,'y'),(3,'z')");return raw;};

test("levels follow the share of the soft daily budget",()=>{
  assert.equal(budgetLevel(0),"NORMAL");assert.equal(budgetLevel(READ_BUDGET.daily*0.69),"NORMAL");
  assert.equal(budgetLevel(READ_BUDGET.daily*0.7),"CONSTRAINED");assert.equal(budgetLevel(READ_BUDGET.daily*0.95),"CRITICAL");
});

test("the meter counts reads and writes through all, first, run and batch without changing results",async()=>{
  const raw=setup(),tally={reads:0,writes:0},db=meteredDb(d1(raw),tally);
  assert.equal((await db.prepare("SELECT a FROM t WHERE a>?").bind(1).all()).results.length,2);
  assert.deepEqual({...await db.prepare("SELECT a,b FROM t WHERE a=?").bind(2).first()},{a:2,b:"y"});
  assert.equal(await db.prepare("SELECT b FROM t WHERE a=?").bind(3).first("b"),"z");
  assert.equal(await db.prepare("SELECT a FROM t WHERE a=99").first(),null);
  await db.prepare("INSERT INTO t VALUES (?,?)").bind(4,"w").run();
  await db.batch([db.prepare("INSERT INTO t VALUES (?,?)").bind(5,"v")]);
  assert.ok(tally.reads>=40&&tally.writes===2,JSON.stringify(tally));
});

test("daily total accumulates, drives the level, and a missing table never sheds work",async()=>{
  const raw=setup(),db=d1(raw),now=Date.parse("2026-12-04T10:00:00Z")/1000;
  await recordReads(db,now,{reads:1000,writes:5});await recordReads(db,now+60,{reads:2_900_000,writes:1});
  const s=await readBudgetLevel(db,now+120);assert.equal(s.rowsRead,2_901_000);assert.equal(s.level,"CONSTRAINED");
  assert.equal((await readBudgetLevel(db,now+86400)).level,"NORMAL","a new UTC day starts from zero");
  assert.equal(budgetDay(now),"2026-12-04");
  const bare=d1(new DatabaseSync(":memory:"));
  assert.deepEqual(await readBudgetLevel(bare,now),{level:"NORMAL",rowsRead:0});
  await recordReads(bare,now,{reads:5,writes:0}); // must not throw
});
