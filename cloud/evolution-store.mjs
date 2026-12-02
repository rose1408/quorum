// Research only. Uploaded source is data, never executed.
function canonical(v) {
  if (v === null || typeof v === "boolean" || typeof v === "string") return JSON.stringify(v);
  if (typeof v === "number" && Number.isFinite(v)) return JSON.stringify(v);
  if (Array.isArray(v)) return "[" + v.map(canonical).join(",") + "]";
  if (v && Object.getPrototypeOf(v) === Object.prototype)
    return "{" + Object.keys(v).sort().map(k => JSON.stringify(k)+":"+canonical(v[k])).join(",") + "}";
  throw new Error("Invalid JSON value");
}
async function digest(s) {
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(s))),b=>b.toString(16).padStart(2,"0")).join("");
}
export async function loadArtifact(db,id) {
  const row=await db.prepare("SELECT * FROM quorum_evolution_artifacts WHERE id=?").bind(id).first();
  if(!row || await digest(row.manifest_json)!==id) throw new Error("Missing or corrupt artifact");
  return JSON.parse(row.manifest_json);
}
export async function saveArtifact(db,m,now=Date.now()) {
  if(m.symbol!=="XAUUSD" || !["pine","mql5","rules-json"].includes(m.language) ||
    typeof m.source!=="string" || !m.source.trim() || new TextEncoder().encode(m.source).length>262144 ||
    typeof m.provider!=="string" || !m.provider.trim() || !Number.isSafeInteger(m.timeframe) || m.timeframe<=0 ||
    !m.settings || Object.getPrototypeOf(m.settings)!==Object.prototype) throw new Error("Invalid artifact");
  if(m.language==="rules-json") {
    const rules=JSON.parse(m.source);
    if(!rules || Object.getPrototypeOf(rules)!==Object.prototype) throw new Error("Invalid rules");
  }
  const parent_id=m.parent_id??null;
  if(parent_id!==null) {
    const p=await loadArtifact(db,parent_id);
    if(p.symbol!==m.symbol || p.provider!==m.provider || p.timeframe!==m.timeframe || p.language!==m.language ||
       (p.source===m.source && canonical(p.settings)===canonical(m.settings))) throw new Error("Invalid challenger");
  }
  const manifest=canonical({schema:1,symbol:m.symbol,language:m.language,source:m.source,provider:m.provider,timeframe:m.timeframe,settings:m.settings,parent_id});
  const id=await digest(manifest);
  await db.prepare("INSERT INTO quorum_evolution_artifacts(id,symbol,provider,timeframe_seconds,manifest_json,parent_id,created_at) VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING").bind(id,m.symbol,m.provider,m.timeframe,manifest,parent_id,now).run();
  await loadArtifact(db,id);
  return id;
}
export async function recordEvidence(db,id,stage,dataset,evidence,now=Date.now()) {
  await loadArtifact(db,id);
  if(!["training","holdout","stress","prospective","rejected"].includes(stage) || typeof dataset!=="string" || !dataset.trim()) throw new Error("Invalid evidence provenance");
  const payload=canonical(evidence), key=await digest(canonical([id,stage,dataset,payload]));
  await db.prepare("INSERT INTO quorum_evolution_evidence(id,artifact_id,stage,dataset_id,evidence_json,created_at) VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING").bind(key,id,stage,dataset,payload,now).run();
  return key;
}
