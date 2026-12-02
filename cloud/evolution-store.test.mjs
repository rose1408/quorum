import test from "node:test";
import assert from "node:assert/strict";
import {saveArtifact,loadArtifact,recordEvidence} from "./evolution-store.mjs";
function fakeDB(){
 const artifacts=new Map(),evidence=new Map();
 return {artifacts,evidence,prepare(sql){return {bind(...a){return {async first(){return artifacts.get(a[0])??null},async run(){if(sql.startsWith("INSERT INTO quorum_evolution_artifacts")){if(!artifacts.has(a[0]))artifacts.set(a[0],{manifest_json:a[4]});}else if(sql.startsWith("INSERT INTO quorum_evolution_evidence")){if(!evidence.has(a[0]))evidence.set(a[0],a);}else throw Error("Unexpected SQL");}}}}}};
}
const baseline={symbol:"XAUUSD",language:"pine",source:"// synthetic fixture",provider:"TEST",timeframe:900,settings:{stop:1.5}};
test("stable identity and challenger lineage",async()=>{
 const db=fakeDB(),id=await saveArtifact(db,baseline);
 assert.equal(await saveArtifact(db,baseline),id);
 assert.equal((await loadArtifact(db,id)).source,baseline.source);
 await assert.rejects(saveArtifact(db,{...baseline,parent_id:id}));
 const child=await saveArtifact(db,{...baseline,parent_id:id,settings:{stop:2}});
 assert.notEqual(child,id);assert.equal((await loadArtifact(db,child)).parent_id,id);
 await assert.rejects(saveArtifact(db,{...baseline,symbol:"STEP_INDEX"}));
});
test("evidence deduplication and corrupt artifact rejection",async()=>{
 const db=fakeDB(),id=await saveArtifact(db,baseline);
 const a=await recordEvidence(db,id,"training","fixture",{netR:1});
 assert.equal(await recordEvidence(db,id,"training","fixture",{netR:1}),a);
 assert.equal(db.evidence.size,1);
 await assert.rejects(recordEvidence(db,id,"prospective","",{netR:1}));
 db.artifacts.get(id).manifest_json="{}";
 await assert.rejects(loadArtifact(db,id));
});
