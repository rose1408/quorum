// Quorum G1 day-of PREFLIGHT: one read-only, fail-closed check that replaces the separate Wrangler commands.
// It talks to the official Cloudflare HTTPS API directly (no Wrangler), so Wrangler's own account/membership lookups (the usual source of "Authentication error 10000")
// and CMD paste problems (the usual source of 6003 / 6111) cannot occur. It CHANGES NOTHING: the only requests it can send are GET requests and one guarded SELECT-only D1 query path.
// usage:  node preflight.mjs <accountId> [outFolder] [--token-env]
// The API token is typed or pasted at a hidden prompt (nothing is echoed and nothing is saved). It is never printed, never written to a file, and redacted from every error.
// Evidence: <outFolder>/preflight-evidence.json (sanitized: names, counts and identifiers only; no secret value, no token, account id shortened). Exit code 0 ONLY if every check passes.
import {mkdirSync,writeFileSync,existsSync} from "node:fs";import {join,dirname} from "node:path";import {fileURLToPath} from "node:url";import {createHash} from "node:crypto";import {spawnSync} from "node:child_process";
const HERE=dirname(fileURLToPath(import.meta.url));
const TB=process.env.QUORUM_TEST_API_BASE,API=TB||"https://api.cloudflare.com/client/v4";
if(TB&&!/^http:\/\/127\.0\.0\.1:\d+$/.test(TB)){console.error("QUORUM_TEST_API_BASE may only be http://127.0.0.1:<port>");process.exit(2);}
const ARGS=process.argv.slice(2),FROM_ENV=ARGS.includes("--token-env");   // --token-env: the launcher (cutover.mjs) hands over the ONE token it read at its hidden prompt, through the environment only
const [ACCT,OUT="preflight-out"]=ARGS.filter(x=>!x.startsWith("--"));
// ---- fixed expectations (from the verified release evidence) ------------------------------------------------------------------------------------------------
const WORKER="quorum-ai",BASELINE="43b343b6-dd9e-4c16-a169-25a7a839e200",CRON="* * * * *";
const PROD_DB="f1aabc02-5767-4b88-be14-25677092e369";
const PROTECTED_DBS=["fd1c8249-14f6-4782-87ab-01621c40c6e7","30ae81ab-b3e4-4495-886b-4940079ba778","3b21620c-a575-4820-a8c1-f1d271a095c5",PROD_DB,"2efc1b10-91b4-486a-abbc-2f878fcd8ab2"];
const BINDINGS={total:11,plain_text:7,secret_text:3,d1:1};
const BUDGET={critical:3_800_000,constrained:2_800_000};
const MIN={holdouts:3,rejections:274,experiments:326,states:568,datasets:23};   // holdouts and calendar must match exactly; the others may only grow
let TOKEN="";const redactAll=s=>{let t=String(s);if(TOKEN)t=t.split(TOKEN).join("[token]");return t.replace(/Bearer\s+\S+/gi,"Bearer [token]");};const redact=s=>redactAll(s).slice(0,240);
const ev={tool:"preflight.mjs",startedUtc:new Date().toISOString(),checks:[],facts:{}};
const mask=a=>a?a.slice(0,4)+"…"+a.slice(-4):"";
const rec=(name,ok,detail)=>{ev.checks.push({name,ok,detail:redact(detail)});console.log((ok?"PASS ":"FAIL ")+name.padEnd(34)+redact(detail));return ok;};
function finish(code,why){ev.finishedUtc=new Date().toISOString();ev.result=code===0?"ALL CHECKS PASSED":"STOPPED: "+redact(why||"a check failed");ev.exitCode=code;
  try{mkdirSync(OUT,{recursive:true});const txt=JSON.stringify(ev,null,2);writeFileSync(join(OUT,"preflight-evidence.json"),txt);console.log("\nEvidence: "+join(OUT,"preflight-evidence.json")+"\nSHA-256 : "+createHash("sha256").update(txt).digest("hex"));}catch(e){console.log("(evidence file not written: "+redact(e.message)+")");}
  console.log("\n"+ev.result+(code===0?"\nSend the evidence file (not the token, not any .salt file) to ChatGPT. Then revoke the token.":"\nNothing was changed. Do not continue to the cutover. Send the evidence file to ChatGPT."));process.exit(code);}
process.on("uncaughtException",e=>{console.error("STOP: "+redact(e&&e.message||e));finish(1,"unexpected error: "+(e&&e.message||e));});
if(!/^[0-9a-f]{32}$/.test(ACCT||"")){console.error("usage: node preflight.mjs <accountId: 32 hex characters> [outFolder]");process.exit(2);}
ev.facts.account=mask(ACCT);
// ---- the only requests this tool can make ------------------------------------------------------------------------------------------------
const SELECT_OK=sql=>/^\s*SELECT\b/i.test(sql)&&!/;\s*\S/.test(sql)&&!/\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|PRAGMA|ATTACH|VACUUM|REINDEX)\b/i.test(sql);
async function api(method,path,body){
  const isQuery=method==="POST"&&path==="/accounts/"+ACCT+"/d1/database/"+PROD_DB+"/query";
  if(method!=="GET"&&!isQuery)throw new Error("refused: this tool only sends GET requests and SELECT queries ("+method+")");
  if(isQuery&&!SELECT_OK(body&&body.sql||""))throw new Error("refused: only a single SELECT statement is allowed");
  const r=await fetch(API+path,{method,redirect:"manual",headers:{Authorization:"Bearer "+TOKEN,...(body?{"Content-Type":"application/json"}:{})},body:body?JSON.stringify(body):undefined});
  const j=await r.json().catch(()=>({}));return {status:r.status,ok:r.ok&&j.success!==false,j,codes:(j.errors||[]).map(e=>e.code).join(",")};}
const HINT={10000:"the token does not authorise this call (missing permission or wrong account)",6003:"the Authorization header was rejected as malformed (usually a mis-pasted token)",6111:"the Authorization header format is invalid (usually quotes, spaces, a line break or 'Bearer ' pasted with the token)",9109:"the token cannot access this resource"};
const why=r=>"HTTP "+r.status+(r.codes?" code "+r.codes:"")+(HINT[r.codes.split(",")[0]]?": "+HINT[r.codes.split(",")[0]]:"");
// ---- secure token input ------------------------------------------------------------------------------------------------
function readHidden(prompt){return new Promise((res,rej)=>{
  if(!process.stdin.isTTY)return rej(new Error("no interactive terminal: run this from a normal CMD window"));
  process.stdout.write(prompt);let s="";process.stdin.setRawMode(true);process.stdin.resume();process.stdin.setEncoding("utf8");
  const on=d=>{for(const ch of d){if(ch==="\r"||ch==="\n"){process.stdin.setRawMode(false);process.stdin.pause();process.stdin.off("data",on);process.stdout.write("\n");return res(s);}
    if(ch==="\u0003"){process.stdin.setRawMode(false);process.exit(130);}
    if(ch==="\u007f"||ch==="\b"){s=s.slice(0,-1);}else s+=ch;}};process.stdin.on("data",on);});}
function checkTokenShape(raw){   // returns [ok, message]; never echoes the value
  const t=raw.replace(/^[\s\u200b\ufeff]+|[\s\u200b\ufeff]+$/g,"");
  if(!t)return [false,"empty input"];
  if(/^bearer/i.test(t))return [false,"the pasted text starts with 'Bearer': paste only the token"];
  if(/\s/.test(t))return [false,"the pasted text contains spaces or line breaks inside it ("+t.length+" characters): paste the token alone, on one line"];
  if(/["'`]/.test(t))return [false,"the pasted text contains quote marks: paste the token without quotes"];
  if(/^(CF_API_TOKEN|CLOUDFLARE_API_TOKEN)=/i.test(t)||t.includes("="))return [false,"the pasted text contains '=': paste only the token, not a 'set NAME=' line"];
  if(!/^[A-Za-z0-9_-]+$/.test(t))return [false,"the pasted text contains characters a Cloudflare API token never has (for example a non-ASCII character)"];
  if(t.length<30||t.length>200)return [false,"the token is "+t.length+" characters; a Cloudflare API token is normally about 40 (it may have been cut off or may be a different kind of credential, such as a Global API Key)"];
  return [true,"shape OK ("+t.length+" characters, letters/digits/-/_ only)",t];}
// ---- main ------------------------------------------------------------------------------------------------
(async()=>{
  console.log("Quorum preflight (read-only). Nothing is changed. Account "+mask(ACCT)+", Worker "+WORKER+".\n");
  let raw=(TB||FROM_ENV)&&process.env.CF_API_TOKEN?process.env.CF_API_TOKEN:await readHidden("Paste the Cloudflare API token (hidden) and press Enter: ");
  const sh=checkTokenShape(raw);TOKEN=(sh[2]||"");
  if(!rec("token shape",sh[0],sh[1]))return finish(2,"token input rejected before any request was sent");
  // token verification is informative: an account-owned token verifies at the account path, a user token at /user; either may be unavailable to a scoped token
  let v=await api("GET","/user/tokens/verify");let via="user";if(!v.ok){const v2=await api("GET","/accounts/"+ACCT+"/tokens/verify");if(v2.ok){v=v2;via="account";}}
  if(v.ok){ev.facts.tokenId=v.j.result&&v.j.result.id;ev.facts.tokenStatus=v.j.result&&v.j.result.status;ev.facts.tokenVerifiedVia=via;
    rec("token verify",v.j.result&&v.j.result.status==="active","active ("+via+" endpoint), token identifier "+(ev.facts.tokenId||"n/a"));}
  else rec("token verify",true,"not reported by either verify endpoint ("+why(v)+"); the real checks below decide");
  // 1 deployments
  const dep=await api("GET","/accounts/"+ACCT+"/workers/scripts/"+WORKER+"/deployments");
  if(!dep.ok)return finish(1,"deployments unavailable: "+why(dep)+" (the token needs Workers Scripts read on this account)");
  const d0=(dep.j.result.deployments||[])[0]||{},vv=d0.versions||[];
  const active=vv.length===1&&vv[0].version_id===BASELINE&&vv[0].percentage===100;ev.facts.activeVersions=vv.map(x=>({id:x.version_id,percentage:x.percentage}));
  if(!rec("active version = baseline at 100%",active,vv.map(x=>x.version_id+" "+x.percentage+"%").join(", ")||"none"))return finish(1,"production is not on the expected baseline version");
  // 2 schedule
  const sc=await api("GET","/accounts/"+ACCT+"/workers/scripts/"+WORKER+"/schedules");
  const crons=sc.ok?((sc.j.result||{}).schedules||[]).map(x=>x.cron):null;
  if(!rec("cron schedule unchanged",!!crons&&crons.length===1&&crons[0]===CRON,crons?crons.join(" | "):why(sc)))return finish(1,"schedule differs from the baseline");
  // 3 bindings of the active version (names and types only)
  const av=await api("GET","/accounts/"+ACCT+"/workers/scripts/"+WORKER+"/versions/"+BASELINE);
  const b=av.ok?(((av.j.result||{}).resources||{}).bindings||[]):null;
  if(b){const cnt=t=>b.filter(x=>x.type===t).length;ev.facts.bindings={total:b.length,plain_text:cnt("plain_text"),secret_text:cnt("secret_text"),d1:cnt("d1"),names:b.map(x=>x.name+":"+x.type).sort()};
    rec("11 bindings (7 plain, 3 secret, 1 D1)",b.length===BINDINGS.total&&cnt("plain_text")===BINDINGS.plain_text&&cnt("secret_text")===BINDINGS.secret_text&&cnt("d1")===BINDINGS.d1,b.length+" total: "+cnt("plain_text")+" plain, "+cnt("secret_text")+" secret, "+cnt("d1")+" d1 (names only, no values)");}
  else rec("11 bindings (7 plain, 3 secret, 1 D1)",false,"not readable: "+why(av));
  // 4 databases
  const dbs=await api("GET","/accounts/"+ACCT+"/d1/database?per_page=100");
  if(!dbs.ok)return finish(1,"D1 list unavailable: "+why(dbs)+" (the token needs D1 read/edit on this account)");
  const ids=(dbs.j.result||[]).map(x=>x.uuid||x.id);ev.facts.databaseCount=ids.length;
  const missing=PROTECTED_DBS.filter(x=>!ids.includes(x));
  rec("five protected databases present",!missing.length,missing.length?"missing: "+missing.join(", "):ids.length+" database(s) in the account, all five protected UUIDs present");
  // 5 D1 read-only queries (SELECT only, enforced in code)
  const q=async sql=>{const r=await api("POST","/accounts/"+ACCT+"/d1/database/"+PROD_DB+"/query",{sql});const rows=r.ok?(((r.j.result||[])[0]||{}).results||[]):null;return {r,rows};};
  const bud=await q("SELECT day, SUM(rows_read) AS rows_read, SUM(rows_written) AS rows_written FROM quorum_read_budget GROUP BY day ORDER BY day DESC LIMIT 4");
  if(bud.rows){ev.facts.readBudget=bud.rows;const worst=Math.max(0,...bud.rows.map(x=>+x.rows_read||0));const today=bud.rows[0]||{};
    const lvl=n=>n>=BUDGET.critical?"CRITICAL":n>=BUDGET.constrained?"CONSTRAINED":"NORMAL";
    rec("D1 read budget not CRITICAL",worst<BUDGET.critical,bud.rows.map(x=>x.day+" "+(+x.rows_read).toLocaleString("en-US")+" "+lvl(+x.rows_read)).join("; ")+" (Quorum's own tracker, not Cloudflare billing)");
    if(lvl(+today.rows_read||0)==="CONSTRAINED")console.log("NOTE today's reading is CONSTRAINED: compare with the D1 metrics page before approving.");}
  else rec("D1 read budget not CRITICAL",false,"query failed: "+why(bud.r));
  const cnt=await q("SELECT (SELECT COUNT(*) FROM rl_holdouts) holdouts,(SELECT COUNT(*) FROM rl_rejections) rejections,(SELECT COUNT(*) FROM rl_experiments) experiments,(SELECT COUNT(*) FROM rl_states) states,(SELECT COUNT(*) FROM rl_datasets) datasets,(SELECT COUNT(*) FROM lab_calendar_evidence) calendar,(SELECT COUNT(*) FROM sqlite_master WHERE tbl_name IN ('rl_identity','rl_reservations','rl_exp_claims')) gov_objects,(SELECT COUNT(*) FROM rl_identity)+(SELECT COUNT(*) FROM rl_reservations)+(SELECT COUNT(*) FROM rl_exp_claims) gov_rows");
  if(cnt.rows&&cnt.rows[0]){const c=cnt.rows[0];ev.facts.protectedCounts=c;
    const bad=[];if(+c.holdouts!==MIN.holdouts)bad.push("holdouts "+c.holdouts+" (must be exactly 3)");if(+c.calendar!==0)bad.push("calendar "+c.calendar+" (must be 0)");
    for(const k of ["rejections","experiments","states","datasets"])if(+c[k]<MIN[k])bad.push(k+" "+c[k]+" is below "+MIN[k]);
    rec("protected counts",!bad.length,bad.length?bad.join("; "):"holdouts "+c.holdouts+", rejections "+c.rejections+", experiments "+c.experiments+", states "+c.states+", datasets "+c.datasets+", calendar "+c.calendar);
    rec("governance objects verify-only",+c.gov_objects===14,c.gov_objects+" objects on the three governance tables, "+c.gov_rows+" governance rows"+(+c.gov_rows>0?" (non-zero: tell ChatGPT; may be legitimate runner writes)":""));}
  else rec("protected counts",false,"query failed: "+why(cnt.r));
  // 6 Time Travel bookmark (read-only)
  const tt=await api("GET","/accounts/"+ACCT+"/d1/database/"+PROD_DB+"/time_travel/bookmark");
  const now=new Date();
  if(tt.ok&&tt.j.result&&tt.j.result.bookmark){ev.facts.timeTravel={bookmark:tt.j.result.bookmark,atUtc:now.toISOString(),atManila:new Date(now.getTime()+8*3600e3).toISOString().replace("Z","+08:00")};
    rec("Time Travel bookmark recorded",true,tt.j.result.bookmark+" at "+ev.facts.timeTravel.atUtc+" UTC");}
  else rec("Time Travel bookmark recorded",false,"not returned: "+why(tt));
  // 7 production snapshot (read-only; uses the shipped snapshot.mjs; the token reaches it only through the child's environment)
  if(ev.checks.some(c=>!c.ok))return finish(1,"an earlier check failed; the snapshot is not taken");
  const snapDir=join(OUT,"before");
  if(existsSync(snapDir))return finish(1,"the folder '"+snapDir+"' already exists: rename or move it first (this tool never overwrites a snapshot)");
  mkdirSync(OUT,{recursive:true});
  const r=spawnSync(process.execPath,[join(HERE,"snapshot.mjs"),"take",ACCT,WORKER,snapDir],{env:{...process.env,CF_API_TOKEN:TOKEN},encoding:"utf8"});
  const so=redactAll((r.stdout||"")+(r.stderr||""));const un=so.split("\n").filter(l=>/UNAVAILABLE/.test(l)&&!/^domains/.test(l));
  writeFileSync(join(OUT,"snapshot-output.txt"),so);
  rec("production snapshot 'before'",r.status===0&&!un.length&&/active_version\s*ok/.test(so),r.status===0?(un.length?"unavailable: "+un.join(" / "):"taken, folder "+snapDir+" (its hidden .salt stays on your computer; never send it)"):"snapshot.mjs exit "+r.status);
  const fail=ev.checks.filter(c=>!c.ok);finish(fail.length?1:0,fail.map(c=>c.name).join(", "));
})();
