// Read-only configuration snapshot and comparison for a Worker. Stores NAMES only: no secret value, no variable value (values become keyed hashes so a change is still detectable), no token, no e-mail address.
// usage: node snapshot.mjs take <accountId> <scriptName> <outFolder> [<earlier folder whose .salt to reuse>]       |       node snapshot.mjs compare <folderBefore> <folderAfter>
// CF_API_TOKEN (read permissions) comes from the environment. An endpoint that answers an error is recorded as {"unavailable":<status>}: check that item in the dashboard instead.
import {mkdirSync,writeFileSync,readFileSync,readdirSync,existsSync} from "node:fs";import {join} from "node:path";import {createHash,createHmac,randomBytes} from "node:crypto";
const [cmd,a,b,c,d]=process.argv.slice(2);const TB=process.env.QUORUM_TEST_API_BASE,API=TB||"https://api.cloudflare.com/client/v4",TOKEN=process.env.CF_API_TOKEN;   // the official HTTPS API unless a LOCAL mock is named
if(TB&&!/^http:\/\/127\.0\.0\.1:\d+$/.test(TB)){console.error("QUORUM_TEST_API_BASE may only be http://127.0.0.1:<port>");process.exit(1);}
process.on("uncaughtException",e=>{console.error("STOP: "+String(e&&e.message||e).replace(TOKEN||"\u0000","[token]").slice(0,200));process.exit(1);});
const NOISE=new Set(["modified_on","created_on","etag","last_deployed_from","deployment_id","id_version","version_id","handlers"]);
const clean=x=>Array.isArray(x)?x.map(clean):x&&typeof x==="object"?Object.fromEntries(Object.keys(x).filter(k=>!NOISE.has(k)).sort().map(k=>[k,clean(x[k])])):x;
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
  const manual=["Zone routes for this Worker (dashboard: the zone's Workers Routes; not covered by this tool)","Cloudflare Access application and policy for the dashboard host (dashboard: Zero Trust, Access)","D1 data (use the row-count queries of the cutover package)","Provider integration settings held outside this Worker"];
  writeFileSync(join(c,"MANUAL-VERIFICATION.txt"),"NOT COVERED BY THIS SNAPSHOT: verify independently (dashboard screenshot, then ChatGPT):\n- "+manual.join("\n- ")+"\n"+(unavail.length?"UNAVAILABLE endpoints (also verify in the dashboard): "+unavail.join(", ")+"\n":""));
  console.log("\nNOT COVERED by this tool, verify independently:\n- "+manual.join("\n- "));
  if(unavail.length)console.log("UNVERIFIED (endpoint unavailable, check in the dashboard): "+unavail.join(", "));
}else if(cmd==="compare"){
  const REQUIRED=["settings","schedules","subdomain","secret_names"];let diff=0,unv=[];
  const salt=f=>{try{return readFileSync(join(f,".salt"),"utf8");}catch{return null;}};
  const sameKey=salt(a)&&salt(a)===salt(b);
  if(!sameKey)console.log("KEY MISMATCH: the two folders were not made with the same .salt, so variable hashes cannot be compared (take the later snapshot with the earlier folder as the last argument)");
  for(const f of readdirSync(a).filter(f=>f.endsWith(".json")&&f!=="deployments.json")){
    let X,Y;try{X=JSON.parse(readFileSync(join(a,f),"utf8"));Y=JSON.parse(readFileSync(join(b,f),"utf8"));}catch(e){console.log("MISSING     "+f);diff++;continue;}
    const ua=X&&X.unavailable!==undefined,ub=Y&&Y.unavailable!==undefined;
    if(ua||ub){if(ua&&ub){console.log("UNVERIFIED  "+f+" (endpoint unavailable in both snapshots: not evidence of sameness)");unv.push(f);}else{console.log("DIFFERS     "+f+" (available in only one snapshot)");diff++;}continue;}
    if(!sameKey&&f==="settings.json"){console.log("UNVERIFIED  "+f+" (different keys: values not comparable)");unv.push(f);continue;}
    if(JSON.stringify(clean(X))===JSON.stringify(clean(Y)))console.log("SAME        "+f);else{console.log("DIFFERS     "+f);diff++;}
  }
  for(const r of REQUIRED)if(!readdirSync(a).includes(r+".json")||!readdirSync(b).includes(r+".json")){console.log("MISSING     required "+r+".json");diff++;}
  console.log("\nNOT COVERED by this tool, verify independently: zone routes, Access application and policy, D1 data, provider integration settings.");
  if(diff){console.log("RESULT: DIFFERENCES FOUND ("+diff+"). Do not continue; show both folders to ChatGPT.");process.exit(1);}
  if(unv.length){console.log("RESULT: UNVERIFIED. The comparable API items are identical but "+unv.length+" could not be verified ("+unv.join(", ")+"). Verify them independently before treating the configuration as unchanged.");process.exit(2);}
  console.log("RESULT: IDENTICAL for the API-visible items (timestamps and ids ignored). Items listed above as NOT COVERED still need independent verification.");process.exit(0);
}else{console.error("usage: take|compare");process.exit(1);}
