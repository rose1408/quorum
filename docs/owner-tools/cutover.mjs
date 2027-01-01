// Quorum G1 production CUTOVER LAUNCHER: one guided run that drives the already verified tools in order. It adds no new deployment logic.
// It does NOT upload or activate anything by itself: every change is made by deploy-inherit.mjs, which keeps its own typed confirmations, strict binding inheritance,
// evidence binding between upload and activation, and rollback. This launcher only pins the inputs, sequences the steps, stops at the first problem and records evidence.
// usage (Windows CMD, in C:\quorum-cutover):  node cutover.mjs <accountId>
// Files that must sit next to it: worker.single.mjs, MANIFEST.json, deploy-inherit.mjs, snapshot.mjs, preflight.mjs (each is hash-checked before anything runs).
// The API token (one token for the whole run: Workers Scripts Edit + D1 Edit) is read once at a hidden prompt and handed to the child tools through their environment only.
import {mkdirSync,writeFileSync,readFileSync,existsSync,unlinkSync} from "node:fs";import {join,dirname} from "node:path";import {fileURLToPath} from "node:url";import {createHash} from "node:crypto";import {spawnSync} from "node:child_process";import {createInterface} from "node:readline/promises";
const HERE=dirname(fileURLToPath(import.meta.url));
const TB=process.env.QUORUM_TEST_API_BASE,TEST=process.env.DEPLOY_TEST==="1";
if(TB&&!/^http:\/\/127\.0\.0\.1:\d+$/.test(TB)){console.error("QUORUM_TEST_API_BASE may only be http://127.0.0.1:<port>");process.exit(2);}
if(TEST&&!TB){console.error("DEPLOY_TEST=1 is only allowed together with a local mock API base");process.exit(2);}
const ACCT=process.argv[2];
// ---- pinned inputs (final-1 release evidence; the tool hashes are those of the reviewed kit) ------------------------------------------------------------------------------------------------
const PIN={bundle:"96996b3955c3eb4449643cd125ad46657953e397f81c5689189b42dc4482e987",manifest:"9b8890c393803dbac1f450e16d9971d5024b28bc2417354ba09a0a663e037602",
  "deploy-inherit.mjs":"cb98f186569cd58996b63aa1da88f63d1a9d9f0e62c1d79187d98ae57ae8c77a","snapshot.mjs":"8c748c18a7f22311ba2975ec2ab1514177b935ec1696aafca364b70f6c1eaf3e","preflight.mjs":"35741c9bb772d66e0430d177c73de2c50de96ce1ba4a6b8b6cfea71132f1ff00"};
const WORKER=TEST?"quorum-deploy-test":"quorum-ai";let BASELINE="43b343b6-dd9e-4c16-a169-25a7a839e200";   // production: fixed; test mode with a local mock: the version recorded in the first snapshot
const BUNDLE=join(process.cwd(),"worker.single.mjs"),MANIFEST=join(process.cwd(),"MANIFEST.json");
const PF=join(process.cwd(),"preflight-out"),OUT=join(process.cwd(),"cutover-out"),EVID="upload-evidence-"+WORKER+".json";
let TOKEN="";const redact=s=>{let t=String(s);if(TOKEN)t=t.split(TOKEN).join("[token]");return t.replace(/Bearer\s+\S+/gi,"Bearer [token]");};
const sha=f=>createHash("sha256").update(readFileSync(f)).digest("hex");
const ev={tool:"cutover.mjs",worker:WORKER,startedUtc:new Date().toISOString(),stages:[]};
let PREV=null;try{PREV=JSON.parse(readFileSync(join(OUT,"cutover-evidence.json"),"utf8"));}catch{}   // a resumed run keeps the earlier run's evidence
const persist=()=>{try{mkdirSync(OUT,{recursive:true});writeFileSync(join(OUT,"cutover-evidence.json"),JSON.stringify(PREV?{...ev,previousRun:PREV}:ev,null,2));}catch{}};   // written after every stage, so a crash still leaves the record that recovery relies on
const chain=o=>o?[o,...chain(o.previousRun)]:[];
const recorded=(name,has)=>chain(PREV?{...ev,previousRun:PREV}:ev).some(r=>(r.stages||[]).some(x=>x.name===name&&x.ok&&(!has||String(x.detail).includes(has))));
const anyStage=name=>chain(PREV?{...ev,previousRun:PREV}:ev).some(r=>(r.stages||[]).some(x=>x.name===name));
const manila=d=>new Date(d.getTime()+8*3600e3).toISOString().replace("Z","+08:00");
const say=m=>console.log(m);
function stage(name,ok,detail){ev.stages.push({name,ok,atUtc:new Date().toISOString(),detail:redact(detail||"")});persist();say((ok?"PASS ":"FAIL ")+name+(detail?"  "+redact(detail):""));return ok;}
function finish(code,why){ev.finishedUtc=new Date().toISOString();if(PREV)ev.previousRun=PREV;ev.result=code===0?"CUTOVER STEPS COMPLETED":"STOPPED: "+redact(why||"");ev.exitCode=code;
  try{mkdirSync(OUT,{recursive:true});const t=JSON.stringify(ev,null,2);writeFileSync(join(OUT,"cutover-evidence.json"),t);say("\nEvidence: "+join(OUT,"cutover-evidence.json")+"\nSHA-256 : "+createHash("sha256").update(t).digest("hex"));}catch(e){say("(evidence not written: "+redact(e.message)+")");}
  say("\n"+ev.result);process.exit(code);}
process.on("uncaughtException",e=>finish(1,"unexpected error: "+(e&&e.message||e)));
if(!/^[0-9a-f]{32}$/.test(ACCT||"")){console.error("usage: node cutover.mjs <accountId: 32 hex characters>");process.exit(2);}
// ---- helpers ------------------------------------------------------------------------------------------------
function readHidden(prompt){return new Promise((res,rej)=>{if(!process.stdin.isTTY)return rej(new Error("no interactive terminal: run this from a normal CMD window"));
  process.stdout.write(prompt);let s="";process.stdin.setRawMode(true);process.stdin.resume();process.stdin.setEncoding("utf8");
  const on=d=>{for(const ch of d){if(ch==="\r"||ch==="\n"){process.stdin.setRawMode(false);process.stdin.pause();process.stdin.off("data",on);process.stdout.write("\n");return res(s);}
    if(ch==="\u0003"){process.stdin.setRawMode(false);process.exit(130);}if(ch==="\u007f"||ch==="\b")s=s.slice(0,-1);else s+=ch;}};process.stdin.on("data",on);});}
function tokenShape(raw){const t=raw.replace(/^[\s\u200b\ufeff]+|[\s\u200b\ufeff]+$/g,"");if(!t)return [false,"empty input"];
  if(/^bearer/i.test(t))return [false,"starts with 'Bearer': paste only the token"];if(/\s/.test(t))return [false,"contains spaces or line breaks: paste the token alone on one line"];
  if(/["'`=]/.test(t))return [false,"contains quotes or '=': paste only the token"];if(!/^[A-Za-z0-9_-]+$/.test(t))return [false,"contains characters a Cloudflare token never has"];
  if(t.length<30||t.length>200)return [false,"is "+t.length+" characters; a Cloudflare API token is normally about 40"];return [true,"",t];}
const confirm=async w=>{const rl=createInterface({input:process.stdin,output:process.stdout});const a=(await rl.question(`Type exactly  ${w}  to continue, anything else stops: `)).trim();rl.close();return a===w;};
const childEnv=()=>{const e={...process.env,CF_API_TOKEN:TOKEN};delete e.CLOUDFLARE_API_TOKEN;return e;};
const node=(script,args,{inherit=false}={})=>{const r=spawnSync(process.execPath,[join(HERE,script),...args],{env:childEnv(),encoding:"utf8",stdio:inherit?"inherit":"pipe",cwd:process.cwd()});
  if(!inherit){const o=redact((r.stdout||"")+(r.stderr||""));if(o.trim())say(o.trimEnd().split("\n").map(l=>"    "+l).join("\n"));return {code:r.status,out:o};}return {code:r.status,out:""};};
const snap=(folder,saltFrom)=>node("snapshot.mjs",["take",ACCT,WORKER,folder,...(saltFrom?[saltFrom]:[])]);
const cmp=(a,b,active)=>node("snapshot.mjs",["compare",a,b,"--expect-active",active]);
// ---- main ------------------------------------------------------------------------------------------------
(async()=>{
  say("Quorum cutover launcher. Production Worker: "+WORKER+". Nothing changes until you type the approval phrase, and every change is made by the verified deploy tool.\nNow: "+new Date().toISOString()+" UTC / "+manila(new Date())+" Manila\n");
  // 1. inputs and tools are exactly the verified ones
  const bad=[];
  for(const f of ["worker.single.mjs","MANIFEST.json"])if(!existsSync(join(process.cwd(),f)))bad.push("missing "+f+" in "+process.cwd());
  for(const f of ["deploy-inherit.mjs","snapshot.mjs","preflight.mjs"])if(!existsSync(join(HERE,f)))bad.push("missing "+f+" next to cutover.mjs");
  if(bad.length)return finish(1,bad.join("; "));
  const got={bundle:sha(BUNDLE),manifest:sha(MANIFEST),"deploy-inherit.mjs":sha(join(HERE,"deploy-inherit.mjs")),"snapshot.mjs":sha(join(HERE,"snapshot.mjs")),"preflight.mjs":sha(join(HERE,"preflight.mjs"))};
  const mism=Object.keys(PIN).filter(k=>!(TEST&&(k==="bundle"||k==="manifest"||k==="preflight.mjs"))&&got[k]!==PIN[k]);
  ev.hashes=got;if(mism.length)return finish(1,"SHA-256 mismatch (expected the verified release files): "+mism.map(k=>k+" is "+got[k]).join("; "));
  stage("inputs and tools match the pinned hashes",true,"bundle "+got.bundle.slice(0,12)+", manifest "+got.manifest.slice(0,12)+", tools checked");
  // 2. token, once
  const raw=TB&&process.env.CF_API_TOKEN?process.env.CF_API_TOKEN:await readHidden("Paste the Cloudflare API token (hidden; Workers Scripts Edit + D1 Edit) and press Enter: ");
  const sh=tokenShape(raw);if(!sh[0])return finish(2,"token input rejected: "+sh[1]);TOKEN=sh[2];
  // 3. where are we? (derived from files, so an interrupted run resumes without uploading twice)
  const haveEvid=existsSync(join(process.cwd(),EVID));let up=haveEvid?JSON.parse(readFileSync(join(process.cwd(),EVID),"utf8")):null;
  if(up&&up.bundleSha256!==got.bundle)return finish(1,EVID+" belongs to a different bundle; move it away and start again");
  if(up&&up.name!==WORKER)return finish(1,EVID+" is for a different Worker; move it away and start again");
  if(up&&anyStage("rollback to baseline"))return finish(1,"a rollback was started in an earlier run, so this upload evidence is retired: move "+EVID+" and the cutover-out folder away and tell ChatGPT before any new attempt");
  const before=join(PF,"before"),before2=join(OUT,"before2"),after=join(OUT,"after");
  if(TEST){try{BASELINE=JSON.parse(readFileSync(join(before,"active_meta.json"),"utf8")).active_version_id;}catch{}}
  if(!up){
    // 3a. preflight evidence: reuse a passing, recent one; otherwise run the preflight now (it never overwrites and never changes anything)
    const pe=join(PF,"preflight-evidence.json");let pev=null;
    if(existsSync(pe)){try{pev=JSON.parse(readFileSync(pe,"utf8"));}catch{}
      const fresh=pev&&pev.finishedUtc&&Date.now()-Date.parse(pev.finishedUtc)<12*3600e3;
      const okp=pev&&pev.exitCode===0&&pev.result==="ALL CHECKS PASSED"&&(TEST||(pev.facts&&(pev.facts.activeVersions||[]).some(v=>v.id===BASELINE&&v.percentage===100)))&&existsSync(join(before,".salt"));
      if(!fresh||!okp)return finish(1,"preflight-out holds an old or failed preflight: rename that folder, then run this launcher again");
      stage("reusing the passing preflight evidence",true,"finished "+pev.finishedUtc+", SHA-256 "+sha(pe).slice(0,16));ev.preflightEvidenceSha256=sha(pe);}
    else{if(TEST)return finish(1,"test mode needs a prepared preflight-out");
      say("Running the preflight (read-only) ...");const r=node("preflight.mjs",[ACCT,"preflight-out","--token-env"]);
      if(r.code!==0)return finish(1,"preflight did not pass (see docs/PREFLIGHT.md)");stage("preflight passed",true,"");ev.preflightEvidenceSha256=sha(pe);}
    // 3b. a fresh second snapshot with the SAME hidden salt, compared with the first: nothing may have changed since the preflight
    const intent=join(OUT,"upload-intent.json");   // written just before an upload is attempted; a crash inside the upload leaves it behind
    if(existsSync(intent)){const ck=node("deploy-inherit.mjs",[ACCT,WORKER,BUNDLE,join(before,"settings.json")]);
      if(/latest uploaded version is not the active one/.test(ck.out))return finish(1,"an earlier attempt may already have uploaded a version that is not live (upload-intent.json). Do NOT upload again: look at the version list in the dashboard and tell ChatGPT");
      if(ck.code!==0)return finish(1,"could not confirm the state after an earlier upload attempt; tell ChatGPT");
      try{unlinkSync(intent);}catch{}}
    if(existsSync(before2))return finish(1,"cutover-out\\before2 already exists without an upload: rename the cutover-out folder and start again");
    let r=snap(before2,before);if(r.code!==0)return finish(1,"snapshot before2 failed");
    r=cmp(before,before2,BASELINE);if(r.code!==0)return finish(1,"before and before2 differ or the active version is not the baseline: stop and tell ChatGPT");
    stage("before2 snapshot IDENTICAL to before",true,"active version is the baseline");
    // 3c. dry run (read-only) of the deploy tool
    r=node("deploy-inherit.mjs",[ACCT,WORKER,BUNDLE,join(before2,"settings.json")]);
    if(r.code!==0||!/DRY RUN only/.test(r.out))return finish(1,"deploy tool dry run did not complete");stage("deploy tool dry run",true,"nothing changed");
    // 3d. the one explicit approval gate before ANY change
    say("\nAbout to UPLOAD (not activate) final-1 to production Worker "+WORKER+". Required: your written approval of the exact cutover text, given to ChatGPT.\n");
    if(!(await confirm("APPROVED "+WORKER+" "+got.bundle.slice(0,8))))return finish(1,"approval phrase not typed; nothing was changed");
    stage("owner approval phrase typed",true,"");
    // 3e. upload: stays separate from activation; deploy-inherit asks its own UPLOAD confirmation
    writeFileSync(intent,JSON.stringify({atUtc:new Date().toISOString(),bundleSha256:got.bundle,note:"an upload was about to be attempted; if this file is still here after a crash, do not upload again before checking the version list"}));
    r=node("deploy-inherit.mjs",[ACCT,WORKER,BUNDLE,join(before2,"settings.json"),"--apply"],{inherit:true});
    if(r.code!==0||!existsSync(join(process.cwd(),EVID))){
      const ck=node("deploy-inherit.mjs",[ACCT,WORKER,BUNDLE,join(before2,"settings.json")]);
      if(/latest uploaded version is not the active one/.test(ck.out))return finish(1,"the upload may have reached Cloudflare without leaving evidence (upload-intent.json kept). Do NOT upload again: check the version list and tell ChatGPT");
      try{unlinkSync(intent);}catch{}
      return finish(1,"upload did not complete; production traffic was not changed by this step");}
    try{unlinkSync(intent);}catch{}
    up=JSON.parse(readFileSync(join(process.cwd(),EVID),"utf8"));stage("version uploaded, NOT live",true,"version "+up.versionId);
  }else say("Resuming: an upload from this folder exists (version "+up.versionId+"); skipping the steps before it.");
  if(!existsSync(before2)||!existsSync(join(before,".salt")))return finish(1,"the before and before2 snapshot folders of this cutover are missing; do not continue, tell ChatGPT");
  // the launcher's own approval gate cannot be skipped by resuming: it is bypassed only when THIS launcher recorded both the approval and the upload of this very version
  if(!(recorded("owner approval phrase typed")&&recorded("version uploaded, NOT live",up.versionId))){
    say("\nThis upload evidence was not created by this launcher's own approved run, so the approval phrase is required again before anything is activated.");
    if(!(await confirm("APPROVED "+WORKER+" "+got.bundle.slice(0,8))))return finish(1,"approval phrase not typed; nothing was changed");
    stage("owner approval phrase typed (resume)",true,"");}
  // 4. activation (separate stage; deploy-inherit re-verifies everything against the upload evidence and asks its own DEPLOY confirmation)
  const dep=node("deploy-inherit.mjs",[ACCT,WORKER,BUNDLE,join(before2,"settings.json")]);   // read-only state read
  const activeNow=(/active deployment:\s*([0-9a-f-]{36})/.exec(dep.out)||[])[1];
  if(activeNow!==up.versionId){
    say("\nNext: ACTIVATE version "+up.versionId+" (100% traffic). The tool will re-check it against the upload evidence first.\n");
    const r=node("deploy-inherit.mjs",[ACCT,WORKER,BUNDLE,join(before2,"settings.json"),"--deploy",up.versionId],{inherit:true});
    if(r.code!==0)return finish(1,"activation did not complete (read the message above; if production is not on the baseline version, use the emergency procedure)");}
  stage("version active at 100%",true,up.versionId);
  // 5. after-snapshot compared with before2 (the proof that only the code changed)
  if(existsSync(after))return finish(1,"cutover-out\\after already exists: rename it and run this launcher again to verify");
  let r=snap(after,before2);if(r.code!==0)return finish(1,"after snapshot failed");
  r=cmp(before2,after,up.versionId);
  if(r.code!==0){stage("after compare IDENTICAL",false,"the configuration differs after activation");
    say("\nThe configuration changed. Recommended: roll back to the baseline version now ("+BASELINE+"). Your typed confirmation is required; the deploy tool asks for its own as well.");
    if(await confirm("ROLLBACK-NOW")){const rb=node("deploy-inherit.mjs",[ACCT,WORKER,BUNDLE,join(before2,"settings.json"),"--rollback",BASELINE],{inherit:true});
      stage("rollback to baseline",rb.code===0,"");if(rb.code===0){const s3=snap(join(OUT,"rolledback"),before2);const c3=cmp(before2,join(OUT,"rolledback"),BASELINE);stage("rolled-back snapshot compared with before2",s3.code===0&&c3.code===0,"exit "+c3.code+" (a cron or other drift shows here)");}}
    return finish(1,"post-activation compare differed; see evidence");}
  stage("after snapshot IDENTICAL to before2 (expected active version)",true,"only the running code changed");
  say("\nG1 steps finished. Next is G2 acceptance (docs/FINAL_CUTOVER_PACKAGE.md section 5): dashboard deployed-script checksum, collectors, authentication, Access. Keep the token until G2 is done, then revoke it. Do not activate the private runner.");
  finish(0);
})();
