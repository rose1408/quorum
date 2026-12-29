// Quorum final-1 production upload with inherited configuration. Reads CF_API_TOKEN from the environment (never typed into chat or files).
// usage: node deploy-inherit.mjs <accountId> <scriptName> <bundle> <before-settings.json> [--apply | --deploy <versionId>]
// DEPLOY_TEST=1 is for the isolated throwaway Worker quorum-deploy-test only. Default is a DRY RUN: nothing is uploaded. Refuses anything but the script name quorum-ai.
import {readFileSync} from "node:fs";import {createHash} from "node:crypto";
const [acct,name,bundle,beforeFile,mode,vid]=process.argv.slice(2);
const API=process.env.CF_API_BASE||"https://api.cloudflare.com/client/v4",TOKEN=process.env.CF_API_TOKEN;
const EXPECT="96996b3955c3eb4449643cd125ad46657953e397f81c5689189b42dc4482e987";
const die=m=>{console.error("STOP: "+m);process.exit(1);};
if(!acct||!name||!bundle||!beforeFile)die("usage: node deploy-inherit.mjs <accountId> <scriptName> <bundle> <before-settings.json> [--apply | --deploy <versionId>]");
const TEST=process.env.DEPLOY_TEST==="1";
if(TEST?name!=="quorum-deploy-test":name!=="quorum-ai")die("script name must be exactly "+(TEST?"quorum-deploy-test (isolated method test)":"quorum-ai"));
if(!TOKEN)die("set CF_API_TOKEN in this window first (do not paste it anywhere else)");
const code=readFileSync(bundle);const h=createHash("sha256").update(code).digest("hex");
if(!TEST&&h!==EXPECT)die("bundle SHA-256 is "+h+", expected "+EXPECT);
const call=async(m,p,b,extra={})=>{const r=await fetch(API+p,{method:m,headers:{Authorization:"Bearer "+TOKEN,...extra},body:b});const j=await r.json().catch(()=>({}));if(!r.ok||j.success===false)die(m+" "+p+" -> "+r.status+" "+JSON.stringify(j.errors||j).slice(0,300));return j.result;};
const live=await call("GET",`/accounts/${acct}/workers/scripts/${name}/settings`);
const before=JSON.parse(readFileSync(beforeFile,"utf8"));const beforeS=before.result||before;
const key=s=>JSON.stringify((s.bindings||[]).map(b=>[b.type,b.name]).sort());
if(key(live)!==key(beforeS))die("live bindings differ from the recorded before-settings.json; re-take the snapshot and investigate");
if(!live.compatibility_date)die("live settings have no compatibility_date");
if(!(live.bindings||[]).length)die("live Worker has no bindings: refusing (wrong script or wrong account)");
const meta={main_module:"worker.single.mjs",compatibility_date:live.compatibility_date,compatibility_flags:live.compatibility_flags||[],
  bindings:(live.bindings||[]).map(b=>({type:"inherit",name:b.name})),annotations:{"workers/message":(TEST?"method test ":"final-1 bundle ")+h.slice(0,12),"workers/tag":TEST?"method-test":"final-1"}};
for(const k of ["observability","limits","placement","logpush","tail_consumers","usage_model"])if(live[k]!==undefined&&live[k]!==null)meta[k]=live[k];
console.log("bundle sha256 ok; bindings inherited:",meta.bindings.map(b=>b.name).join(", "));console.log("metadata:",JSON.stringify({...meta,bindings:"(inherit x"+meta.bindings.length+")"}));
if(mode==="--apply"){
  const fd=new FormData();fd.append("metadata",new Blob([JSON.stringify(meta)],{type:"application/json"}),"metadata.json");
  fd.append("worker.single.mjs",new Blob([code],{type:"application/javascript+module"}),"worker.single.mjs");
  const v=await call("POST",`/accounts/${acct}/workers/scripts/${name}/versions?bindings_inherit=strict`,fd);
  console.log("VERSION UPLOADED (not deployed). version id:",v.id);
}else if(mode==="--deploy"){
  if(!vid)die("give the version id");
  const d=await call("POST",`/accounts/${acct}/workers/scripts/${name}/deployments`,JSON.stringify({strategy:"percentage",versions:[{version_id:vid,percentage:100}],annotations:{"workers/message":"final-1"}}),{"Content-Type":"application/json"});
  console.log("DEPLOYED:",JSON.stringify(d).slice(0,300));
}else console.log("DRY RUN only. Nothing uploaded.");
