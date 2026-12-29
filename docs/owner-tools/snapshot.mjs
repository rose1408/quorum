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
  for(const [k,p] of Object.entries(items)){
    const r=await fetch(API+p,{headers:{Authorization:"Bearer "+TOKEN}});const j=await r.json().catch(()=>({}));
    let out=r.ok&&j.success!==false?strip(j.result):{unavailable:r.status};
    if(k==="secret_names"&&Array.isArray(out))out=out.map(s=>({name:s.name,type:s.type})).sort((x,y)=>x.name<y.name?-1:1);
    const txt=JSON.stringify(out,null,2);writeFileSync(join(c,k+".json"),txt);console.log(k.padEnd(13),(r.ok?"ok":"UNAVAILABLE "+r.status).padEnd(18),createHash("sha256").update(txt).digest("hex").slice(0,16));
  }
}else if(cmd==="compare"){
  let bad=0;for(const f of readdirSync(a).filter(f=>f.endsWith(".json")&&f!=="deployments.json")){
    let x,y;try{x=JSON.stringify(clean(JSON.parse(readFileSync(join(a,f),"utf8"))));y=JSON.stringify(clean(JSON.parse(readFileSync(join(b,f),"utf8"))));}catch(e){console.log("MISSING "+f);bad++;continue;}
    if(x===y)console.log("SAME     "+f);else{bad++;console.log("DIFFERS  "+f);}
  }
  console.log(bad?"RESULT: DIFFERENCES FOUND ("+bad+"). Do not continue; show both folders to ChatGPT.":"RESULT: IDENTICAL (timestamps and ids ignored)");process.exit(bad?1:0);
}else{console.error("usage: take|compare");process.exit(1);}
