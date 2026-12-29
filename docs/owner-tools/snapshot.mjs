// Read-only configuration snapshot and comparison for a Worker. Never prints or stores secret VALUES (the API returns names only).
// usage: node snapshot.mjs take <accountId> <scriptName> <outFolder>       |       node snapshot.mjs compare <folderBefore> <folderAfter>
// CF_API_TOKEN (read permissions) comes from the environment. An endpoint that answers an error is recorded as {"unavailable":<status>}: check that item in the dashboard instead.
import {mkdirSync,writeFileSync,readFileSync,readdirSync} from "node:fs";import {join} from "node:path";import {createHash} from "node:crypto";
const [cmd,a,b,c]=process.argv.slice(2);const API=process.env.CF_API_BASE||"https://api.cloudflare.com/client/v4",TOKEN=process.env.CF_API_TOKEN;
const NOISE=new Set(["modified_on","created_on","etag","last_deployed_from","deployment_id","id_version","version_id","handlers"]);
const clean=x=>Array.isArray(x)?x.map(clean):x&&typeof x==="object"?Object.fromEntries(Object.keys(x).filter(k=>!NOISE.has(k)).sort().map(k=>[k,clean(x[k])])):x;
const strip=x=>{if(Array.isArray(x))return x.map(strip);if(x&&typeof x==="object"){const o={};for(const k of Object.keys(x))o[k]=(k==="text"&&x.type==="secret_text")?"[not stored]":strip(x[k]);return o;}return x;};
if(cmd==="take"){
  if(!TOKEN||!a||!b||!c){console.error("usage: node snapshot.mjs take <accountId> <scriptName> <outFolder> (set CF_API_TOKEN first)");process.exit(1);}
  mkdirSync(c,{recursive:true});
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
