// Fail-closed guard for rule modules supplied by the private strategy package. PREPARED, NOT WIRED: no Worker code imports this yet.
// A missing, partial or neutral-stub rule module is a PRIVATE_MODULE_MISSING error, never a silent fallback. No strategy logic lives here.
export const NEUTRAL_STUB="NEUTRAL_STUB",PRIVATE_MODULE_MISSING="PRIVATE_MODULE_MISSING";
export class PrivateModuleMissing extends Error{constructor(reasons){super(PRIVATE_MODULE_MISSING+": "+reasons.join("; "));this.code=PRIVATE_MODULE_MISSING;this.reasons=reasons;this.strategyWorkDone=false;}}
export function requirePrivateRules(mod,exportsNeeded,{testFixtureRun=false}={}){
  const why=[];
  if(!mod||typeof mod!=="object")throw new PrivateModuleMissing(["rule module is absent"]);
  if(mod.marker===NEUTRAL_STUB&&!testFixtureRun)why.push("module is a "+NEUTRAL_STUB);
  for(const n of exportsNeeded||[])if(typeof mod[n]!=="function")why.push("missing export "+n);
  if(why.length)throw new PrivateModuleMissing(why);
  return mod;
}
export async function sha256Hex(bytes){const d=await crypto.subtle.digest("SHA-256",bytes);return [...new Uint8Array(d)].map(b=>b.toString(16).padStart(2,"0")).join("");}
// bytes: the bundle to be uploaded; manifest: parsed MANIFEST.json. Returns [] only when the bundle's hash equals the manifest's.
export async function bundleProblems(bytes,manifest){
  const why=[],b=manifest&&manifest.bundle;
  if(!b||typeof b.sha256!=="string")return ["manifest has no bundle hash"];
  if(await sha256Hex(bytes)!==b.sha256)why.push("bundle SHA-256 differs from the manifest");
  return why;
}
