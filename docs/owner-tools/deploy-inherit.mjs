// Quorum final-1 production upload with INHERITED configuration. Two separate, individually confirmed steps: --apply uploads a version (NOT live), --deploy <versionId> makes it live.
// usage: node deploy-inherit.mjs <accountId> <scriptName> <bundle> <before-settings.json> [--apply | --deploy <versionId>]       (no flag = dry run, nothing is sent except reads)
// Needs CF_API_TOKEN in the environment (type it into your own window only; it is never printed, written or sent anywhere except api.cloudflare.com).
// DEPLOY_TEST=1 is for the throwaway Worker quorum-deploy-test only (no bundle-hash or production-shape checks).
import {readFileSync} from "node:fs";import {createHash} from "node:crypto";import {createInterface} from "node:readline/promises";
const [acct,name,bundle,beforeFile,mode,vid]=process.argv.slice(2);
const TEST=process.env.DEPLOY_TEST==="1",EXPECT="96996b3955c3eb4449643cd125ad46657953e397f81c5689189b42dc4482e987",TOKEN=process.env.CF_API_TOKEN;
const BASE=process.env.CF_API_BASE||"https://api.cloudflare.com/client/v4";
const PROD_SHAPE={plain_text:7,secret_text:3,d1:1};      // 11 production bindings as inspected on 2026-12-29; edit ONLY if a fresh snapshot proves a legitimate change
const die=m=>{console.error("STOP: "+m);process.exit(1);};
process.on("uncaughtException",e=>die("unexpected error: "+String(e&&e.message||e).replace(TOKEN||"\u0000","[token]").slice(0,300)));
if(!acct||!name||!bundle||!beforeFile)die("usage: node deploy-inherit.mjs <accountId> <scriptName> <bundle> <before-settings.json> [--apply | --deploy <versionId>]");
if(!/^[0-9a-f]{32}$/.test(acct))die("accountId must be 32 hex characters");
if(TEST?name!=="quorum-deploy-test":name!=="quorum-ai")die("script name must be exactly "+(TEST?"quorum-deploy-test (isolated method test)":"quorum-ai"));
if(mode&&mode!=="--apply"&&mode!=="--deploy")die("unknown option "+mode);
if(mode==="--deploy"&&!/^[0-9a-f-]{36}$/.test(vid||""))die("--deploy needs the full version id printed by --apply");
if(!TOKEN)die("set CF_API_TOKEN in this window first");
if(process.env.CF_API_BASE&&!/^http:\/\/127\.0\.0\.1[:/]/.test(BASE))die("CF_API_BASE may only point to 127.0.0.1 (local test)");
const code=readFileSync(bundle);const h=createHash("sha256").update(code).digest("hex");
if(!TEST&&h!==EXPECT)die("bundle SHA-256 is "+h+", expected "+EXPECT);
const call=async(m,p,b,extra={})=>{const r=await fetch(BASE+p,{method:m,headers:{Authorization:"Bearer "+TOKEN,...extra},body:b,signal:AbortSignal.timeout(90000)});const j=await r.json().catch(()=>({}));if(!r.ok||j.success===false)die(m+" "+p.replace(/\?.*/,"")+" -> HTTP "+r.status+" "+JSON.stringify((j.errors||[]).map(e=>({code:e.code,message:e.message}))).slice(0,300));return j.result;};
const confirm=async w=>{const rl=createInterface({input:process.stdin,output:process.stdout});const a=(await rl.question(`Type exactly  ${w}  to continue, anything else aborts: `)).trim();rl.close();if(a!==w)die("not confirmed; nothing was changed");};
const names=a=>JSON.stringify([...new Set((a||[]).map(b=>b.name))].sort());
const A=`/accounts/${acct}/workers/scripts/${name}`;
const live=await call("GET",A+"/settings");
const before=JSON.parse(readFileSync(beforeFile,"utf8"));const beforeS=before.result||before;
const key=s=>JSON.stringify((s.bindings||[]).map(b=>[b.type,b.name]).sort());
if(key(live)!==key(beforeS))die("live bindings differ from the recorded before-settings.json; re-take the snapshot and investigate");
if(!live.compatibility_date)die("live settings have no compatibility_date");
if(!(live.bindings||[]).length)die("live Worker has no bindings: wrong script or wrong account");
if(!TEST){const c={};for(const b of live.bindings)c[b.type]=(c[b.type]||0)+1;if(JSON.stringify(Object.entries(c).sort())!==JSON.stringify(Object.entries(PROD_SHAPE).sort()))die("binding counts "+JSON.stringify(c)+" do not match the inspected production shape "+JSON.stringify(PROD_SHAPE));}
const dep=await call("GET",A+"/deployments");const cur=(dep.deployments||[])[0];
const curV=cur&&cur.versions||[];console.log("active deployment:",curV.map(v=>v.version_id+" "+v.percentage+"%").join(", ")||"(unknown)");
if(curV.length!==1||curV[0].percentage!==100)die("the active deployment is not a single version at 100%; resolve that first");
const meta={main_module:"worker.single.mjs",compatibility_date:live.compatibility_date,compatibility_flags:live.compatibility_flags||[],
  bindings:(live.bindings||[]).map(b=>({type:"inherit",name:b.name})),annotations:{"workers/message":(TEST?"method test ":"final-1 bundle ")+h.slice(0,12),"workers/tag":TEST?"method-test":"final-1"}};
for(const k of ["observability","limits","placement","logpush","tail_consumers","usage_model"])if(live[k]!==undefined&&live[k]!==null)meta[k]=live[k];
console.log("bundle sha256:",h);console.log("bindings to inherit ("+meta.bindings.length+", names only):",meta.bindings.map(b=>b.name).join(", "));
console.log("settings carried:",JSON.stringify({compatibility_date:meta.compatibility_date,compatibility_flags:meta.compatibility_flags,observability:meta.observability}));
if(mode==="--apply"){
  await confirm("UPLOAD "+name);
  const fd=new FormData();fd.append("metadata",new Blob([JSON.stringify(meta)],{type:"application/json"}),"metadata.json");
  fd.append("worker.single.mjs",new Blob([code],{type:"application/javascript+module"}),"worker.single.mjs");
  const v=await call("POST",A+"/versions?bindings_inherit=strict",fd);
  console.log("VERSION UPLOADED, NOT LIVE. version id:",v.id,"\nTraffic is unchanged. Next: --deploy "+v.id);
}else if(mode==="--deploy"){
  const v=await call("GET",A+"/versions/"+vid);
  const resolved=(v.resources&&v.resources.bindings)||null;
  if(!resolved)die("cannot read the version's resolved bindings; do not deploy; inspect the version in the dashboard and send the output to ChatGPT");
  if(names(resolved)!==names(live.bindings))die("the version's bindings "+names(resolved)+" differ from live "+names(live.bindings)+"; not deploying");
  console.log("version "+vid+" resolves exactly the live binding names.");
  await confirm("DEPLOY "+name+" "+vid.slice(0,8));
  const d=await call("POST",A+"/deployments",JSON.stringify({strategy:"percentage",versions:[{version_id:vid,percentage:100}],annotations:{"workers/message":TEST?"method test":"final-1"}}),{"Content-Type":"application/json"});
  const after=await call("GET",A+"/deployments");const nv=((after.deployments||[])[0]||{}).versions||[];
  console.log("DEPLOYED. active deployment now:",nv.map(x=>x.version_id+" "+x.percentage+"%").join(", "),"\nNow run the snapshot compare.");
}else console.log("DRY RUN only. Nothing was uploaded or changed.");
