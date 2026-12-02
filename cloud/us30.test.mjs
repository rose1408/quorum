import test from "node:test";import assert from "node:assert/strict";import {readFileSync} from "node:fs";
import {weeklyDipSignals,allDayLongSignals,weeklyDipPlan,allDayLongPlan,weekdayOf,minuteOfDay,localMidnight} from "./us30.mjs";
const load=n=>{const j=JSON.parse(readFileSync(new URL("./fixtures/"+n,import.meta.url)));return {candles:j.candles.map(([ts,open,high,low,close])=>({ts,open,high,low,close})),signals:j.signals,plans:j.plans};};
const near=(a,b)=>Math.abs(a-b)<=1e-9*Math.max(1,Math.abs(b));
for(const [file,rule,fn,planFn] of [["weekly_dip_real.json","Weekly dip",weeklyDipSignals,weeklyDipPlan],["all_day_long_real.json","All day long",allDayLongSignals,allDayLongPlan]]){
  test(rule+" decisions match the Python engine",()=>{
    const {candles,signals}=load(file),got=fn(candles),mine=[];got.forEach((g,k)=>{if(g)mine.push([k,g.side]);});
    assert.deepEqual(mine,signals);assert.ok(signals.length>=5);});
  test(rule+" plans (entry, stop, exit time, signal time) match the Python engine",()=>{
    const {candles,plans}=load(file),sig=fn(candles);
    for(const [k,entry,stop,exitTs,ts] of plans){const p=planFn(candles,sig,k);
      assert.ok(near(p.entry,entry));assert.ok(near(p.stop,stop));assert.equal(p.exitTs,exitTs);assert.equal(p.ts,ts);assert.equal(p.tp1,null);}});
  test(rule+" decisions never change when later candles are cut off",()=>{
    const {candles}=load(file),full=fn(candles),cut=Math.floor(candles.length*0.7),part=fn(candles.slice(0,cut));
    assert.deepEqual(part.map(x=>x&&x.exitTs),full.slice(0,cut).map(x=>x&&x.exitTs));});
}
test("the weekly dip trades only in the Monday window and exits Wednesday 04:55 Philippine time",()=>{
  const {candles}=load("weekly_dip_real.json"),sig=weeklyDipSignals(candles);
  for(const s of sig.filter(Boolean)){assert.ok(weekdayOf(s.now,8)===0||weekdayOf(s.now,8)===1);assert.equal(weekdayOf(s.exitTs,8),2);assert.equal(minuteOfDay(s.exitTs,8),4*60+55);assert.ok(s.exitTs>s.now);}
  const weeks=new Set(sig.filter(Boolean).map(s=>localMidnight(s.now,8)));assert.equal(weeks.size,sig.filter(Boolean).length,"one trade per window");});
test("all-day-long enters inside 07:05 to 07:10 and exits 05:50 the next morning",()=>{
  const {candles}=load("all_day_long_real.json"),sig=allDayLongSignals(candles);
  for(const s of sig.filter(Boolean)){const m=minuteOfDay(s.now,8);assert.ok(m>=425&&m<=430);assert.equal(minuteOfDay(s.exitTs,8),5*60+50);assert.ok(s.exitTs>s.now&&s.exitTs-s.now<=86400);}});
test("no signals without 25 completed days of history",()=>{
  const {candles}=load("weekly_dip_real.json"),few=weeklyDipSignals(candles.slice(0,1000));assert.ok(few.every(x=>x===null));assert.ok(few.dailyCloses<25);});
test("seeded daily closes give the same Monday-dip decisions as full history, and stored closes always win",()=>{
  const {candles}=load("weekly_dip_real.json"),cut=Math.floor(candles.length*0.6),tail=candles.slice(cut);
  const byDay=new Map();for(const c of candles.slice(0,cut))byDay.set(Math.floor((c.ts+3600)/86400),c.close); // rule day = UTC+1 days (07:00 Manila start)
  const seed=[...byDay].map(([day,close])=>({day,close}));
  const full=weeklyDipSignals(candles),seeded=weeklyDipSignals(tail,{},undefined,seed);
  const want=full.map((s,k)=>s&&candles[k].ts).filter((t,k)=>t&&k>=cut),got=seeded.map((s,k)=>s&&tail[k].ts).filter(Boolean);
  assert.deepEqual(got,want);assert.ok(want.length>=1);
  assert.ok(seeded.dailyCloses>=25);
  const noSeed=weeklyDipSignals(tail);assert.ok(noSeed.dailyCloses<seeded.dailyCloses);
  // a seed day inside the stored range is ignored
  const poisoned=seed.concat([{day:Math.floor((tail[10].ts+3600)/86400),close:1}]);
  assert.deepEqual(weeklyDipSignals(tail,{},undefined,poisoned).map(x=>x&&x.ma),seeded.map(x=>x&&x.ma));
});
