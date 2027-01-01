// Quorum final-1 production upload with INHERITED configuration. Two separate, individually confirmed steps:
//   --apply            uploads a version that is NOT live and writes upload-evidence-<name>.json (version id, bundle hash, version number, script etag, the active version at that moment)
//   --deploy <id>      makes exactly that uploaded version live, only if everything still matches the evidence; then verifies the active version and 100% traffic
//   --rollback <id>    makes an EARLIER version live again (typed confirmation), polls (bounded) until the active deployment is that version at 100%, then optionally confirms the RUNTIME
// Optional with --deploy and --rollback:  --url <https://...> --expect "<text the response must contain>"   (bounded runtime confirmation; the token is never sent there)
// usage: node deploy-inherit.mjs <accountId> <scriptName> <bundle> <before-settings.json> [--apply | --deploy <versionId>]       (no flag = dry run: reads only)
// Needs CF_API_TOKEN in the environment (type it into your own window only; never printed, written or sent anywhere except the official Cloudflare API).
// DEPLOY_TEST=1 is for the throwaway Workers quorum-deploy-test and quorum-t1c-test only. Requests always go to the official HTTPS API; only a LOCAL mock (QUORUM_TEST_API_BASE=http://127.0.0.1:<port>) may override it, never for quorum-ai.
import {readFileSync,writeFileSync,existsSync} from "node:fs";import {createHash} from "node:crypto";import {createInterface} from "node:readline/promises";
const [acct,name,bundle,beforeFile,mode,vid,...rest]=process.argv.slice(2);
const opt=n=>{const i=rest.indexOf(n);return i>=0?rest[i+1]:undefined;};const URL_=opt("--url"),EXPECT_=opt("--expect"),POLL=Math.min(5000,Math.max(10,Number(process.env.QUORUM_POLL_MS)||5000));
const TEST=process.env.DEPLOY_TEST==="1",EXPECT="96996b3955c3eb4449643cd125ad46657953e397f81c5689189b42dc4482e987",TOKEN=process.env.CF_API_TOKEN;
const OFFICIAL="https://api.cloudflare.com/client/v4",TESTBASE=process.env.QUORUM_TEST_API_BASE;
const BASE=TESTBASE||OFFICIAL;
const PROD_SHAPE={plain_text:7,secret_text:3,d1:1};      // 11 production bindings as inspected on 2026-12-29; edit ONLY if a fresh snapshot proves a legitimate change
const die=m=>{console.error("STOP: "+m);process.exit(1);};
process.on("uncaughtException",e=>die("unexpected error: "+String(e&&e.message||e).replace(TOKEN||"\u0000","[token]").slice(0,300)));
if(!acct||!name||!bundle||!beforeFile)die("usage: node deploy-inherit.mjs <accountId> <scriptName> <bundle> <before-settings.json> [--apply | --deploy <versionId>]");
if(!/^[0-9a-f]{32}$/.test(acct))die("accountId must be 32 hex characters");
const TEST_NAMES=["quorum-deploy-test","quorum-t1c-test"];   // the only throwaway Workers this tool will touch in test mode
if(TEST?!TEST_NAMES.includes(name):name!=="quorum-ai")die("script name must be exactly "+(TEST?"one of "+TEST_NAMES.join(", ")+" (isolated method tests)":"quorum-ai"));
if(mode&&!["--apply","--deploy","--rollback"].includes(mode))die("unknown option "+mode);
if((mode==="--deploy"||mode==="--rollback")&&!/^[0-9a-f-]{36}$/.test(vid||""))die(mode+" needs the full version id (from --apply, or from the dashboard version list for a rollback)");
if((URL_===undefined)!==(EXPECT_===undefined))die("--url and --expect must be given together");
if(URL_!==undefined&&!(/^https:\/\/[^\s/]+(\/\S*)?$/.test(URL_)||(TESTBASE&&/^http:\/\/127\.0\.0\.1:\d+(\/\S*)?$/.test(URL_))))die("--url must be an https:// address (a local mock may use http://127.0.0.1:<port> in test mode)");
if(URL_!==undefined&&!EXPECT_)die("--expect must not be empty");
if(!TOKEN)die("set CF_API_TOKEN in this window first");
if(TESTBASE&&!/^http:\/\/127\.0\.0\.1:\d+$/.test(TESTBASE))die("QUORUM_TEST_API_BASE may only be http://127.0.0.1:<port> (a local mock)");
if(TESTBASE&&name==="quorum-ai")die("the production Worker is never addressed through a test API base");
if(!TESTBASE&&BASE!==OFFICIAL)die("internal error: API base is not the official Cloudflare API");
const code=readFileSync(bundle);const h=createHash("sha256").update(code).digest("hex");
if(!TEST&&h!==EXPECT)die("bundle SHA-256 is "+h+", expected "+EXPECT);
const call=async(m,p,b,extra={})=>{const r=await fetch(BASE+p,{method:m,headers:{Authorization:"Bearer "+TOKEN,...extra},body:b,signal:AbortSignal.timeout(90000)});const j=await r.json().catch(()=>({}));if(!r.ok||j.success===false)die(m+" "+p.replace(/\?.*/,"")+" -> HTTP "+r.status+" "+JSON.stringify((j.errors||[]).map(e=>({code:e.code,message:e.message}))).slice(0,300));return j.result;};
const confirm=async w=>{const rl=createInterface({input:process.stdin,output:process.stdout});const a=(await rl.question(`Type exactly  ${w}  to continue, anything else aborts: `)).trim();rl.close();if(a!==w)die("not confirmed; nothing was changed");};
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const runtimeConfirm=async()=>{if(URL_===undefined){console.log("RUNTIME NOT CHECKED (no --url): confirm the running version separately before relying on this.");return;}
  for(let i=0;i<36;i++){try{const r=await fetch(URL_,{signal:AbortSignal.timeout(15000),redirect:"manual"});const t=await r.text();if(r.ok&&t.includes(EXPECT_)){console.log("RUNTIME CONFIRMED after "+(i+1)+" attempt(s): the response contains the expected text.");return;}}catch{}await sleep(POLL);}
  die("RUNTIME NOT CONFIRMED: the URL did not return the expected text within the bound (about 3 minutes). Rollbacks and deployments can need time to propagate; wait and re-check by hand. Do NOT assume the old or new code is serving.");};
const pollActive=async(want)=>{let last=null;for(let i=0;i<24;i++){const a=await activeOf();last=a.id||a.bad;if(a.id===want)return i+1;await sleep(POLL);}die("NOT CONFIRMED: after the bounded wait (about 2 minutes) the active deployment is "+last+" instead of "+want+" at 100%. Check the dashboard before doing anything else.");};
const nt=a=>JSON.stringify((a||[]).map(b=>[b.type,b.name]).sort());
const A=`/accounts/${acct}/workers/scripts/${name}`,EVID=`upload-evidence-${name}.json`;
const activeOf=async()=>{const d=await call("GET",A+"/deployments");const cur=((d.deployments||[])[0])||{};const v=cur.versions||[];return v.length===1&&v[0].percentage===100?{id:v[0].version_id}:{bad:v.map(x=>x.version_id+" "+x.percentage+"%").join(", ")||"(unknown)"};};
const versionsDesc=async()=>{const vl=await call("GET",A+"/versions");const it=Array.isArray(vl)?vl:(vl&&(vl.items||vl.versions))||[];
  if(!it.length||!it.every(i=>typeof i.number==="number"&&i.id))die("cannot read the version list shape; send the dashboard version list to ChatGPT");return [...it].sort((a,b)=>b.number-a.number);};
// ---- live configuration must still equal the recorded snapshot and the inspected shape
const live=await call("GET",A+"/settings");
const before=JSON.parse(readFileSync(beforeFile,"utf8"));const beforeS=before.result||before;
if(nt(live.bindings)!==nt(beforeS.bindings))die("live bindings differ from the recorded before-settings.json; re-take the snapshot and investigate");
if(!live.compatibility_date)die("live settings have no compatibility_date");
if(!(live.bindings||[]).length)die("live Worker has no bindings: wrong script or wrong account");
{const c={};for(const b of live.bindings)c[b.type]=(c[b.type]||0)+1;const same=JSON.stringify(Object.entries(c).sort())===JSON.stringify(Object.entries(PROD_SHAPE).sort());
 if(TEST&&same)die("this Worker has the production binding shape; refusing to treat it as the throwaway test Worker");
 if(!TEST&&!same)die("binding counts "+JSON.stringify(c)+" do not match the inspected production shape "+JSON.stringify(PROD_SHAPE));}
const act=await activeOf();console.log("active deployment:",act.id?act.id+" 100%":act.bad);
if(!act.id)die("the active deployment is not a single version at 100%; resolve that first");
const vs=await versionsDesc();
console.log("bundle sha256:",h);console.log("bindings to inherit ("+live.bindings.length+", names only):",live.bindings.map(b=>b.name).join(", "));
if(mode!=="--deploy"&&mode!=="--rollback"){   // ---- before an upload: inheritance resolves against the LATEST uploaded version, which must be the active one
  if(vs[0].id!==act.id){   // e.g. a second cycle after a rollback: inheritance copies from the LATEST uploaded version, so it must carry exactly the ACTIVE version's bindings
    const ra=((await call("GET",A+"/versions/"+act.id)).resources||{}).bindings,rl=((await call("GET",A+"/versions/"+vs[0].id)).resources||{}).bindings;
    if(!ra||!rl)die("the latest uploaded version ("+vs[0].id+") is not the active one ("+act.id+") and their bindings cannot be read to compare; investigate first");
    const same=nt(ra)===nt(rl)&&ra.every(x=>{const o=rl.find(y=>y.name===x.name);return Object.keys(x).every(k=>k==="text"||JSON.stringify(x[k])===JSON.stringify(o[k]));});
    if(!same)die("the latest uploaded version ("+vs[0].id+") is not the active one ("+act.id+") and its bindings differ; inherited bindings would come from the wrong version. Investigate first.");
    console.log("note: the latest uploaded version is not the active one (normal after a rollback); their bindings are identical, so inheritance is safe.");}
}
const meta={main_module:"worker.single.mjs",compatibility_date:live.compatibility_date,compatibility_flags:live.compatibility_flags||[],
  bindings:(live.bindings||[]).map(b=>({type:"inherit",name:b.name})),annotations:{"workers/message":(TEST?"method test ":"final-1 bundle ")+h.slice(0,12),"workers/tag":TEST?"method-test":"final-1"}};
if(live.placement)meta.placement=live.placement;     // only fields the documented version upload accepts; observability, logpush, tail consumers, limits are not carried by a version upload: the snapshot compare proves them unchanged
if(mode==="--apply"){
  console.log("settings carried:",JSON.stringify({compatibility_date:meta.compatibility_date,compatibility_flags:meta.compatibility_flags,placement:meta.placement}));
  await confirm("UPLOAD "+name);
  const fd=new FormData();fd.append("metadata",new Blob([JSON.stringify(meta)],{type:"application/json"}),"metadata.json");
  fd.append("worker.single.mjs",new Blob([code],{type:"application/javascript+module"}),"worker.single.mjs");
  const v=await call("POST",A+"/versions?bindings_inherit=strict",fd);
  const ev={name,versionId:v.id,number:v.number,etag:(v.resources&&v.resources.script&&v.resources.script.etag)||null,bundleSha256:h,activeVersionAtUpload:act.id,
    previousVersionId:vs[0].id,bindingsAtUpload:nt(live.bindings),uploadedAt:new Date().toISOString()};
  writeFileSync(EVID,JSON.stringify(ev,null,2));
  console.log("VERSION UPLOADED, NOT LIVE. version id:",v.id,"\nEvidence written to",EVID,(ev.etag?"":"\nNOTE: the upload response carried no script etag; activation will rely on the version id, number and bundle hash only."),"\nTraffic is unchanged. Next: --deploy "+v.id);
}else if(mode==="--deploy"){
  if(!existsSync(EVID))die("no "+EVID+" in this folder: activation needs the evidence written by --apply in this same folder");
  const ev=JSON.parse(readFileSync(EVID,"utf8"));
  if(ev.name!==name)die("evidence is for "+ev.name+", not "+name);
  if(ev.versionId!==vid)die("evidence records version "+ev.versionId+", not the requested "+vid+"; refusing an unrelated version");
  if(ev.bundleSha256!==h)die("the bundle file now hashes to "+h+" but the upload recorded "+ev.bundleSha256+"; refusing");
  if(act.id!==ev.activeVersionAtUpload)die("the active version changed since the upload ("+ev.activeVersionAtUpload+" -> "+act.id+"); investigate before activating anything");
  if(vs[0].id!==vid||vs[0].number!==ev.number&&ev.number!==undefined)die("the requested version is not the latest uploaded version (or its number changed); another version was staged after the upload; refusing");
  if(!vs[1]||vs[1].id!==(ev.previousVersionId||ev.activeVersionAtUpload))die("the version uploaded just before this one is not the one that was latest at upload time; refusing");
  const v=await call("GET",A+"/versions/"+vid);
  const resolved=(v.resources&&v.resources.bindings)||null;
  if(!resolved)die("cannot read the version's resolved bindings; do not deploy; inspect the version in the dashboard and send the output to ChatGPT");
  if(nt(resolved)!==nt(live.bindings))die("the version's bindings (name and type) differ from live; not deploying. version: "+nt(resolved)+" live: "+nt(live.bindings));
  for(const lb of live.bindings){const r=resolved.find(x=>x.name===lb.name);for(const k of Object.keys(lb)){if(k==="text"||!(k in r))continue;if(JSON.stringify(lb[k])!==JSON.stringify(r[k]))die("binding "+lb.name+" field "+k+" differs between the version and live");}}
  const etag=v.resources&&v.resources.script&&v.resources.script.etag;
  if(ev.etag){if(etag!==ev.etag)die("the version's script etag differs from the one recorded at upload; refusing");}
  else if(!TEST)die("the upload recorded no script etag, so the version cannot be tied to the uploaded content; ask ChatGPT before continuing");
  console.log("version "+vid+" matches the upload evidence (version id, number, bundle hash, etag, binding names and types, previous active version).");
  console.log("NOTE: matching names and types is not proof that variable values or resource ids are identical: the snapshot compare after deployment is the proof.");
  await confirm("DEPLOY "+name+" "+vid.slice(0,8));
  await call("POST",A+"/deployments",JSON.stringify({strategy:"percentage",versions:[{version_id:vid,percentage:100}],annotations:{"workers/message":TEST?"method test":"final-1"}}),{"Content-Type":"application/json"});
  await pollActive(vid);const after={id:vid};
  const l2=await call("GET",A+"/settings");if(nt(l2.bindings)!==nt(live.bindings))die("DEPLOYED but the live binding list changed afterwards: roll back now and compare the snapshots");
  console.log("DEPLOYED and VERIFIED: active deployment is "+after.id+" at 100%.");await runtimeConfirm();console.log("Now run the snapshot take and compare (the compare reads the ACTIVE version, not only the latest uploaded one).");
}else if(mode==="--rollback"){
  if(vid===act.id)die("that version is already the active one; nothing to roll back");
  if(!vs.some(x=>x.id===vid))die("that version id is not in this Worker's version list; refusing");
  const rv=await call("GET",A+"/versions/"+vid);const rb=(rv.resources&&rv.resources.bindings)||null;
  if(!rb)die("cannot read the target version's bindings; do not roll back with this tool; use the dashboard rollback and follow the manual procedure");
  console.log("rolling back from "+act.id+" to version "+vid+" (number "+(vs.find(x=>x.id===vid)||{}).number+"). A rollback changes ONLY which version serves traffic: it does not restore cron triggers, variables edited later, secrets, routes or Access.");
  await confirm("ROLLBACK "+name+" "+vid.slice(0,8));
  await call("POST",A+"/deployments",JSON.stringify({strategy:"percentage",versions:[{version_id:vid,percentage:100}],annotations:{"workers/message":"rollback"}}),{"Content-Type":"application/json"});
  const n=await pollActive(vid);console.log("ROLLBACK DEPLOYMENT VERIFIED after "+n+" check(s): active deployment is "+vid+" at 100%.");
  await runtimeConfirm();
  console.log("Do NOT edit variables, secrets or cron triggers in the dashboard now: such an edit creates a new version from the LATEST uploaded version and can re-activate it. Run: node snapshot.mjs take ... then compare against the before-snapshot.");
}else console.log("DRY RUN only. Nothing was uploaded or changed.");
