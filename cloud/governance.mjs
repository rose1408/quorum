// Shared research governance for the Worker-side engines (V8, V12, rule runner, MTF paper tests). It uses the SAME tables as the Python research ledger
// (rl_identity, rl_states, rl_holdouts), so a hypothesis registered by any engine is visible to every other one.
//
// Enforcement, not recordkeeping: promotionGate() is consulted before an engine starts a shadow/paper account for a candidate. Registration is
// best-effort and can never stop market-data collection. Until the additive schema exists (a production migration that needs owner approval) the module
// reports mode "UNMIGRATED": registration is skipped, promotion is REFUSED (fail closed) and data collection is untouched. A read failure also fails closed.
//
// A fingerprint match means "same normalized specification", never proven behavioural equivalence. Specs must be plain data (no labels or names),
// ASCII, and must avoid floats with an integral value (JSON would print 1 for 1.0, unlike the Python side).
export const SPEC_VERSION="spec-1";
const canon=v=>{if(v===null||typeof v!=="object")return JSON.stringify(v);if(Array.isArray(v))return "["+v.map(canon).join(",")+"]";
  return "{"+Object.keys(v).sort().map(k=>JSON.stringify(k)+":"+canon(v[k])).join(",")+"}";};
const sha=async s=>[...new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(s)))].map(b=>b.toString(16).padStart(2,"0")).join("");
export const specFingerprint=(spec,{symbol,provider,timeframe,settings={}})=>sha(canon({v:SPEC_VERSION,spec,m:[symbol,provider,Number(timeframe)],s:settings}));
const HEX64=/^[0-9a-f]{64}$/,RELATIONS=new Set(["NEW","SEMANTIC_MATCH","EXACT_ONLY"]);
const missing=e=>/no such table|does not exist/i.test(String(e?.message??e));

export async function mode(db){
  try{await db.prepare("SELECT 1 FROM rl_identity LIMIT 1").first();return "ENFORCING";}
  catch(e){return missing(e)?"UNMIGRATED":"UNAVAILABLE";}
}
// Atomic link: one statement decides the lineage, so concurrent registrations of the same fingerprint cannot create two lineages.
export async function registerHypothesis(db,{engine,artifactId,spec,symbol,provider,timeframe,settings={},now}){
  try{
    const m=await mode(db);if(m!=="ENFORCING")return {ok:false,mode:m};
    const fp=await specFingerprint(spec,{symbol,provider,timeframe,settings}),srcSha=await sha(canon(spec));
    await db.prepare("INSERT OR IGNORE INTO rl_identity(artifact_id,engine,fp_version,semantic_fp,source_sha256,lineage_root,relation,linked_to,at) "+
      "SELECT ?,?,?,?,?,COALESCE((SELECT lineage_root FROM rl_identity WHERE fp_version=? AND semantic_fp=? ORDER BY seq LIMIT 1),?),"+
      "CASE WHEN EXISTS(SELECT 1 FROM rl_identity WHERE fp_version=? AND semantic_fp=?) THEN 'SEMANTIC_MATCH' ELSE 'NEW' END,"+
      "(SELECT artifact_id FROM rl_identity WHERE fp_version=? AND semantic_fp=? ORDER BY seq LIMIT 1),?")
      .bind(artifactId,engine,SPEC_VERSION,fp,srcSha,SPEC_VERSION,fp,artifactId,SPEC_VERSION,fp,SPEC_VERSION,fp,now).run();
    return {ok:true,mode:m,...(await db.prepare("SELECT engine,lineage_root,relation,linked_to FROM rl_identity WHERE artifact_id=?").bind(artifactId).first())};
  }catch(e){return {ok:false,mode:"UNAVAILABLE",error:String(e?.message??e).slice(0,120)};}   // never throws: collection must continue
}
// Promotion = starting a shadow/paper account for a candidate. Denied when the registered identity is invalid, when the lineage has a REJECTED member
// recorded by any engine (a relocated or renamed rejected hypothesis needs owner review), or when governance cannot be read while migrated.
export async function promotionGate(db,{artifactId}){
  const m=await mode(db);
  if(m==="UNMIGRATED")return {allowed:false,code:"GOVERNANCE_NOT_INITIALISED",note:"governance tables are not applied; promotion is refused (release blocker until the additive migration is applied)"};
  if(m!=="ENFORCING")return {allowed:false,code:"GOVERNANCE_UNAVAILABLE"};
  try{
    const r=await db.prepare("SELECT lineage_root,relation,fp_version,source_sha256,semantic_fp FROM rl_identity WHERE artifact_id=?").bind(artifactId).first();
    if(!r)return {allowed:false,code:"NOT_REGISTERED",note:"register the hypothesis before promoting it"};
    if(!(r.lineage_root&&RELATIONS.has(r.relation)&&r.fp_version&&r.source_sha256&&(r.semantic_fp===null||HEX64.test(r.semantic_fp))))return {allowed:false,code:"REGISTRY_CORRUPT"};
    const rej=await db.prepare("SELECT 1 AS x FROM rl_identity i JOIN rl_states s ON s.artifact_id=i.artifact_id WHERE i.lineage_root=? AND s.state='REJECTED' LIMIT 1").bind(r.lineage_root).first().catch(e=>missing(e)?null:Promise.reject(e));
    if(rej)return {allowed:false,code:"LINEAGE_HAS_REJECTION",note:"owner review required"};
    return {allowed:true,code:"OK",lineage_root:r.lineage_root};
  }catch(e){return {allowed:false,code:"GOVERNANCE_UNAVAILABLE"};}
}

// Registers the engines' own hypotheses once per UTC day (one cheap read per run once registered). The VTA/MTF paper tests are registered for lineage
// visibility only: they stay exploratory and isolated, they never reach a promotion path. Best effort; never throws; no-op until migrated.
export async function registerStatic(db,{specs,now}){
  try{
    if((await mode(db))!=="ENFORCING")return {ok:false};
    const day=Math.floor(now/86400),sentinel=await sha("static|"+day);
    if(await db.prepare("SELECT 1 AS x FROM rl_identity WHERE artifact_id=?").bind(sentinel).first())return {ok:true,already:true};
    for(const sp of specs)await registerHypothesis(db,{...sp,artifactId:await sha("static|"+sp.engine+"|"+sp.symbol+"|"+sp.provider+"|"+sp.timeframe+"|"+canon(sp.spec)),now});
    await db.prepare("INSERT OR IGNORE INTO rl_identity(artifact_id,engine,fp_version,semantic_fp,source_sha256,lineage_root,relation,linked_to,at) VALUES (?,?,?,NULL,?,?,?,NULL,?)")
      .bind(sentinel,"registry",SPEC_VERSION,sentinel,sentinel,"EXACT_ONLY",now).run();
    return {ok:true,registered:specs.length};
  }catch(e){return {ok:false};}
}
