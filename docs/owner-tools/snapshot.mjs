// Read-only configuration snapshot and comparison for a Worker. Stores NAMES only: no secret value, no variable value (values become keyed hashes so a change is still detectable), no token, no e-mail address.
// usage: node snapshot.mjs take <accountId> <scriptName> <outFolder> [<earlier folder whose .salt to reuse>]       |       node snapshot.mjs compare <folderBefore> <folderAfter> [--assume-same-salt]
// CF_API_TOKEN (read permissions) comes from the environment. An endpoint that answers an error is recorded as {"unavailable":<status>}: check that item in the dashboard instead.
import {mkdirSync,writeFileSync,readFileSync,readdirSync,existsSync} from "node:fs";import {join} from "node:path";import {createHash,createHmac,randomBytes} from "node:crypto";
const [cmd,a,b,c,d]=process.argv.slice(2);const TB=process.env.QUORUM_TEST_API_BASE,API=TB||"https://api.cloudflare.com/client/v4",TOKEN=process.env.CF_API_TOKEN;   // the official HTTPS API unless a LOCAL mock is named
if(TB&&!/^http:\/\/127\.0\.0\.1:\d+$/.test(TB)){console.error("QUORUM_TEST_API_BASE may only be http://127.0.0.1:<port>");process.exit(1);}
process.on("uncaughtException",e=>{console.error("STOP: "+String(e&&e.message||e).replace(TOKEN||"\u0000","[token]").slice(0,200));process.exit(1);});
const NOISE=new Set(["modified_on","created_on","etag","last_deployed_from","deployment_id","id_version","version_id","handlers"]);
// Version annotations written by Cloudflare or by deploy-inherit.mjs differ between versions by design. ONLY these three keys are ignored; any other annotation key, or any other metadata, still counts as a difference.
const KNOWN_ANNOTATIONS=new Set(["workers/message","workers/tag","workers/triggered_by"]);
const clean=(x,k="")=>{if(Array.isArray(x))return x.map(i=>clean(i));if(x&&typeof x==="object"){
  let keys=Object.keys(x).filter(kk=>!NOISE.has(kk));
  if(k==="annotations")keys=keys.filter(kk=>!KNOWN_ANNOTATIONS.has(kk));
  const o=Object.fromEntries(keys.sort().map(kk=>[kk,clean(x[kk],kk)]));
  return k==="annotations"&&!Object.keys(o).length?undefined:o;}return x;};
const cleanTop=x=>JSON.parse(JSON.stringify(clean(x))||"null");
let SALT="";const vh=v=>"hmac:"+createHmac("sha256",SALT).update(String(v)).digest("hex").slice(0,16);
const SENSITIVE=/(token|secret|password|passwd|api[_-]?key|authorization|credential|private|email)/i;
const strip=(x,k="")=>{if(Array.isArray(x))return x.map(i=>strip(i,k));if(x&&typeof x==="object"){const o={};for(const kk of Object.keys(x)){
  if(kk==="text"&&typeof x[kk]==="string")o[kk]=vh(x[kk]);                                 // binding values (plain_text and secret_text): never stored
  else if(SENSITIVE.test(kk)&&typeof x[kk]==="string")o[kk]="[redacted]";
  else o[kk]=strip(x[kk],kk);}return o;}return x;};
if(cmd==="take"){
  if(!TOKEN||!a||!b||!c){console.error("usage: node snapshot.mjs take <accountId> <scriptName> <outFolder> (set CF_API_TOKEN first)");process.exit(1);}
  mkdirSync(c,{recursive:true});
  if(!/^[0-9a-f]{32}$/.test(a)){console.error("accountId must be 32 hex characters");process.exit(1);}
  SALT=d&&existsSync(join(d,".salt"))?readFileSync(join(d,".salt"),"utf8"):randomBytes(16).toString("hex");writeFileSync(join(c,".salt"),SALT);   // keep .salt on your computer; do NOT send it
  const items={settings:`/accounts/${a}/workers/scripts/${b}/settings`,schedules:`/accounts/${a}/workers/scripts/${b}/schedules`,subdomain:`/accounts/${a}/workers/scripts/${b}/subdomain`,
    secret_names:`/accounts/${a}/workers/scripts/${b}/secrets`,domains:`/accounts/${a}/workers/domains?service=${b}`,deployments:`/accounts/${a}/workers/scripts/${b}/deployments`};
  const unavail=[];
  for(const [k,p] of Object.entries(items)){
    const r=await fetch(API+p,{headers:{Authorization:"Bearer "+TOKEN}});const j=await r.json().catch(()=>({}));
    let out=r.ok&&j.success!==false?strip(j.result):{unavailable:r.status};if(out&&out.unavailable)unavail.push(k);
    if(k==="secret_names"&&Array.isArray(out))out=out.map(s=>({name:s.name,type:s.type})).sort((x,y)=>x.name<y.name?-1:1);
    const txt=JSON.stringify(out,null,2);writeFileSync(join(c,k+".json"),txt);console.log(k.padEnd(13),(r.ok?"ok":"UNAVAILABLE "+r.status).padEnd(18),createHash("sha256").update(txt).digest("hex").slice(0,16));
  }
  // The settings endpoint shows the LATEST UPLOADED version; the version that actually serves traffic is read from the active deployment.
  {let act=null;try{const dj=JSON.parse(readFileSync(join(c,"deployments.json"),"utf8"));const vv=(Array.isArray(dj)?dj[0]:(dj.deployments||[])[0])?.versions||[];if(vv.length===1&&vv[0].percentage===100)act=vv[0].version_id;}catch{}
   let av={unavailable:"no single active version at 100%"};
   if(act){const r=await fetch(API+`/accounts/${a}/workers/scripts/${b}/versions/${act}`,{headers:{Authorization:"Bearer "+TOKEN}});const j=await r.json().catch(()=>({}));
     av=r.ok&&j.success!==false&&j.result?strip({bindings:(j.result.resources||{}).bindings,script_runtime:(j.result.resources||{}).script_runtime}):{unavailable:r.status};
     if(!r.ok||!av.bindings)av={unavailable:r.status||"bindings not reported"};}
   if(av.unavailable!==undefined)unavail.push("active_version");
   const txt=JSON.stringify(av,null,2);writeFileSync(join(c,"active_version.json"),txt);writeFileSync(join(c,"active_meta.json"),JSON.stringify({active_version_id:act}));
   console.log("active_version".padEnd(13),(av.unavailable!==undefined?"UNAVAILABLE":"ok").padEnd(18),act||"(none)");}
  const manual=["Zone routes for this Worker (dashboard: the zone's Workers Routes; not covered by this tool)","Cloudflare Access application and policy for the dashboard host (dashboard: Zero Trust, Access)","D1 data (use the row-count queries of the cutover package)","Provider integration settings held outside this Worker"];
  writeFileSync(join(c,"MANUAL-VERIFICATION.txt"),"NOT COVERED BY THIS SNAPSHOT: verify independently (dashboard screenshot, then ChatGPT):\n- "+manual.join("\n- ")+"\n"+(unavail.length?"UNAVAILABLE endpoints (also verify in the dashboard): "+unavail.join(", ")+"\n":""));
  console.log("\nNOT COVERED by this tool, verify independently:\n- "+manual.join("\n- "));
  if(unavail.length)console.log("UNVERIFIED (endpoint unavailable, check in the dashboard): "+unavail.join(", "));
}else if(cmd==="compare"){
  const flags=process.argv.slice(5);const assume=flags.includes("--assume-same-salt"),ei=flags.indexOf("--expect-active"),expectActive=ei>=0?flags[ei+1]:undefined;let diff=0;const unv=[];
  const salt=f=>{try{return readFileSync(join(f,".salt"),"utf8");}catch{return null;}};
  const sameKey=assume||(salt(a)&&salt(a)===salt(b));
  if(!sameKey)console.log("KEY MISMATCH: the two folders were not made with the same .salt (or a .salt is missing), so variable hashes cannot be compared. Take the later snapshot with the earlier folder as the last argument, or pass --assume-same-salt for sanitized evidence that was made that way.");
  const rd=(f,n)=>{try{return JSON.parse(readFileSync(join(f,n),"utf8"));}catch{return undefined;}};
  const HASHED=new Set(["settings.json","active_version.json"]);
  const AV_KEYS=["bindings","compatibility_date","compatibility_flags"];const avA=rd(a,"active_version.json"),avB=rd(b,"active_version.json");const avOk=!!(avA&&avB&&avA.unavailable===undefined&&avB.unavailable===undefined&&sameKey);
  const files=["settings.json","schedules.json","subdomain.json","secret_names.json","domains.json","active_version.json"];
  for(const f of files){
    const X=rd(a,f),Y=rd(b,f);
    if(X===undefined&&Y===undefined&&f==="domains.json")continue;
    if(X===undefined||Y===undefined){if(f==="active_version.json"){console.log("UNVERIFIED  "+f+" (not present in both snapshots; an older-format snapshot cannot prove which version is active)");unv.push(f);}else{console.log("MISSING     "+f);diff++;}continue;}
    const ua=X&&X.unavailable!==undefined,ub=Y&&Y.unavailable!==undefined;
    if(ua||ub){if(ua&&ub){console.log("UNVERIFIED  "+f+" (endpoint unavailable in both snapshots: not evidence of sameness)");unv.push(f);}else{console.log("DIFFERS     "+f+" (available in only one snapshot)");diff++;}continue;}
    if(!sameKey&&HASHED.has(f)){console.log("UNVERIFIED  "+f+" (different keys: variable hashes not comparable)");unv.push(f);continue;}
    let CX=cleanTop(X),CY=cleanTop(Y);
    if(f==="settings.json"&&avOk){for(const k of AV_KEYS){delete CX[k];delete CY[k];}}   // these are carried by a VERSION: the active-version file decides them, not the latest uploaded version
    if(JSON.stringify(CX)===JSON.stringify(CY))console.log("SAME        "+f+(f==="settings.json"&&avOk?" (versioned keys judged from active_version.json)":""));else{console.log("DIFFERS     "+f);diff++;}
  }
  // the version that actually serves traffic
  const ma=rd(a,"active_meta.json"),mb=rd(b,"active_meta.json");
  if(ma&&mb)console.log("ACTIVE VERSION  before "+(ma.active_version_id||"?")+"   after "+(mb.active_version_id||"?")+"   (a different id is expected after a deployment or rollback; only the CONTENT of active_version.json decides)");
  if(expectActive!==undefined){if(mb&&mb.active_version_id===expectActive)console.log("ACTIVE VERSION is the expected "+expectActive);else{console.log("DIFFERS     the active version is "+((mb&&mb.active_version_id)||"unknown")+" but "+expectActive+" was expected (for example a dashboard edit after a rollback re-activated another version)");diff++;}}
  console.log("NOTE        settings.json shows the LATEST UPLOADED version, which can differ from the active one after a rollback; active_version.json is the active-version evidence.");
  // named settings fields, independently listed
  const sa=rd(a,"settings.json"),sb=rd(b,"settings.json");
  if(sa&&sb&&sa.unavailable===undefined&&sb.unavailable===undefined){
    const ca=cleanTop(sa)||{},cb=cleanTop(sb)||{};
    for(const k of ["observability","logpush","tail_consumers","limits","placement","usage_model","compatibility_date","compatibility_flags"]){
      if(avOk&&AV_KEYS.includes(k)){console.log("  field "+k.padEnd(20)+"judged from the active version (above)");continue;}
      const pa=k in ca,pb=k in cb;
      if(!pa&&!pb)console.log("  field "+k.padEnd(20)+"NOT REPORTED by the API in either snapshot: verify in the dashboard");
      else if(JSON.stringify(ca[k])===JSON.stringify(cb[k]))console.log("  field "+k.padEnd(20)+"same");
      else{console.log("  field "+k.padEnd(20)+"DIFFERS");}}}
  console.log("\nNOT COVERED by this tool, verify independently: zone routes, Access application and policy, D1 data, provider integration settings, and any field above marked NOT REPORTED.");
  if(diff){console.log("RESULT: DIFFERENCES FOUND ("+diff+"). Do not continue; show both folders to ChatGPT.");process.exit(1);}
  if(unv.length){console.log("RESULT: UNVERIFIED. The comparable API items are identical but "+unv.length+" could not be verified ("+unv.join(", ")+"). Verify them independently before treating the configuration as unchanged.");process.exit(2);}
  console.log("RESULT: IDENTICAL for the API-visible items (timestamps, ids and the three known version annotations ignored). Items listed above as NOT COVERED still need independent verification.");process.exit(0);
}else{console.error("usage: take|compare");process.exit(1);}
