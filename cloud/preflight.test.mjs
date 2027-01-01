// Tests for docs/owner-tools/preflight.mjs against a LOCAL mock of the Cloudflare API only (no network, no real token).
import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import {spawn} from "node:child_process";
import {mkdtempSync,readFileSync,readdirSync,existsSync,mkdirSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {join,dirname} from "node:path";
import {fileURLToPath} from "node:url";

const TOOLS=join(dirname(fileURLToPath(import.meta.url)),"..","docs","owner-tools");
const ACCT="a1b2c3d4".repeat(4),TOKEN="tok-TOPSECRET-pf1"+"x".repeat(23);
const BASE="43b343b6-dd9e-4c16-a169-25a7a839e200",PROD="f1aabc02-5767-4b88-be14-25677092e369";
const DBS=["fd1c8249-14f6-4782-87ab-01621c40c6e7","30ae81ab-b3e4-4495-886b-4940079ba778","3b21620c-a575-4820-a8c1-f1d271a095c5",PROD,"2efc1b10-91b4-486a-abbc-2f878fcd8ab2"];

function makeMock(over={}){
  const S={log:[],active:[{version_id:BASE,percentage:100}],cron:"* * * * *",dbs:[...DBS],
    counts:{holdouts:3,rejections:274,experiments:326,states:568,datasets:23,calendar:0,gov_objects:14,gov_rows:0},
    budget:[{day:"2027-01-01",rows_read:1300000,rows_written:10},{day:"2026-12-31",rows_read:2178432,rows_written:9},{day:"2026-12-30",rows_read:2154731,rows_written:9},{day:"2026-12-29",rows_read:2226906,rows_written:9}],
    bookmark:"00000123-0000abcd-00004fff-deadbeef",authFail:null,echoToken:false,bindings:null,...over};
  const binds=S.bindings||[...Array(7)].map((_,i)=>({type:"plain_text",name:"P"+i,text:"v"+i})).concat([...Array(3)].map((_,i)=>({type:"secret_text",name:"S"+i})),[{type:"d1",name:"DB",id:PROD}]);
  const srv=http.createServer((q,s)=>{const ch=[];q.on("data",c=>ch.push(c));q.on("end",()=>{const body=Buffer.concat(ch).toString();const u=q.url;S.log.push({m:q.method,u,body,auth:q.headers.authorization});
    const out=(r,status=200)=>{s.statusCode=status;s.setHeader("content-type","application/json");s.end(JSON.stringify({success:status<400,result:r,errors:status<400?[]:[{code:S.authFail||1000,message:S.echoToken?"bad credential "+TOKEN:"x"}]}));};
    if(S.authFail&&!u.includes("tokens/verify"))return out(null,403);
    if(u==="/user/tokens/verify")return out({id:"tokid0123456789abcdef0123456789ab",status:"active"});
    if(u.endsWith("/deployments"))return out({deployments:[{id:"d",versions:S.active}]});
    if(u.endsWith("/schedules"))return out({schedules:[{cron:S.cron}]});
    if(u.includes("/versions/"))return out({resources:{bindings:binds,script_runtime:{compatibility_date:"2026-11-30"}}});
    if(u.startsWith("/accounts/"+ACCT+"/d1/database?"))return out(S.dbs.map(x=>({uuid:x,name:"n"})));
    if(u.endsWith("/query")&&q.method==="POST"){const sql=JSON.parse(body).sql;if(/quorum_read_budget/.test(sql))return out([{results:S.budget}]);return out([{results:[S.counts]}]);}
    if(u.endsWith("/time_travel/bookmark"))return out({bookmark:S.bookmark});
    if(u.endsWith("/settings"))return out({bindings:binds,compatibility_date:"2026-11-30",compatibility_flags:[]});
    if(u.endsWith("/secrets"))return out(binds.filter(b=>b.type==="secret_text").map(b=>({name:b.name,type:"secret_text"})));
    if(u.endsWith("/subdomain"))return out({enabled:true});
    if(u.includes("/workers/domains"))return out([]);
    return out(null,404);});});
  return new Promise(r=>srv.listen(0,"127.0.0.1",()=>r({S,port:srv.address().port,close:()=>srv.close()})));
}
function run(port,{token=TOKEN,args=[ACCT],env={},out}={}){
  const dir=out||mkdtempSync(join(tmpdir(),"pf-"));
  return new Promise(res=>{const p=spawn(process.execPath,[join(TOOLS,"preflight.mjs"),...args.map(a=>a==="OUT"?dir:a),...(args.length===1?[dir]:[])],{env:{...process.env,QUORUM_TEST_API_BASE:"http://127.0.0.1:"+port,CF_API_TOKEN:token,...env},cwd:dir});
    let o="";p.stdout.on("data",d=>o+=d);p.stderr.on("data",d=>o+=d);p.on("close",code=>res({code,o,dir}));});}
const evidence=dir=>JSON.parse(readFileSync(join(dir,"preflight-evidence.json"),"utf8"));
const allText=dir=>{let t="";const walk=d=>{for(const f of readdirSync(d,{withFileTypes:true})){const p=join(d,f.name);f.isDirectory()?walk(p):t+=readFileSync(p,"utf8");}};walk(dir);return t;};

test("happy path: exit 0, every check passes, snapshot taken, only GET and SELECT sent, no token anywhere",async()=>{
  const m=await makeMock();const r=await run(m.port);m.close();
  assert.equal(r.code,0,r.o);assert.match(r.o,/ALL CHECKS PASSED/);
  const e=evidence(r.dir);assert.ok(e.checks.length>=10&&e.checks.every(c=>c.ok),JSON.stringify(e.checks.filter(c=>!c.ok)));
  assert.equal(e.facts.timeTravel.bookmark,m.S.bookmark);assert.equal(e.facts.bindings.total,11);
  assert.ok(existsSync(join(r.dir,"before",".salt")));assert.ok(existsSync(join(r.dir,"before","active_version.json")));
  for(const x of m.S.log){assert.ok(x.m==="GET"||(x.m==="POST"&&x.u.endsWith("/"+PROD+"/query")&&/^\s*SELECT/i.test(JSON.parse(x.body).sql)),"non-read request: "+x.m+" "+x.u);assert.equal(x.auth,"Bearer "+TOKEN);}
  assert.ok(!allText(r.dir).replace(/\.salt/g,"").includes(TOKEN),"token written to a file");assert.ok(!r.o.includes(TOKEN));
  const ev=JSON.stringify(e);assert.ok(!ev.includes(ACCT),"full account id in evidence");assert.ok(!/"v[0-6]"/.test(ev),"binding values in evidence");
  rmSync(r.dir,{recursive:true,force:true});
});
for(const [name,tok,re] of [["quotes",'"tok-TOPSECRET-pf1-abcdefghijklmnop"',/quote/],["inner space","tok-TOPSECRET pf1-abcdefghijklmnopqrstuv",/spaces or line breaks/],["Bearer prefix","Bearer tok-TOPSECRET-pf1-abcdefghijklmnop",/Bearer/],["set line","CF_API_TOKEN=tok-TOPSECRET-pf1-abcdefghij",/'='/],["too short","abc123",/characters/]]){
  test("token shape refused before any request: "+name,async()=>{const m=await makeMock();const r=await run(m.port,{token:tok});m.close();
    assert.equal(r.code,2,r.o);assert.match(r.o,re);assert.equal(m.S.log.length,0,"a request was sent");assert.ok(!r.o.includes("TOPSECRET"),"token text echoed");rmSync(r.dir,{recursive:true,force:true});});}
test("surrounding spaces and a trailing line break are removed, nothing else",async()=>{const m=await makeMock();const r=await run(m.port,{token:"  "+TOKEN+" \r\n"});m.close();assert.equal(r.code,0,r.o);assert.equal(m.S.log[0].auth,"Bearer "+TOKEN);rmSync(r.dir,{recursive:true,force:true});});
test("wrong active version stops, no snapshot",async()=>{const m=await makeMock({active:[{version_id:"6827d82e-cbed-4dfb-802f-a91d0ea6c548",percentage:100}]});const r=await run(m.port);m.close();
  assert.equal(r.code,1);assert.match(r.o,/FAIL active version/);assert.ok(!existsSync(join(r.dir,"before")));rmSync(r.dir,{recursive:true,force:true});});
test("split deployment stops",async()=>{const m=await makeMock({active:[{version_id:BASE,percentage:50},{version_id:"x",percentage:50}]});const r=await run(m.port);m.close();assert.equal(r.code,1);assert.ok(!existsSync(join(r.dir,"before")));rmSync(r.dir,{recursive:true,force:true});});
test("cron drift stops",async()=>{const m=await makeMock({cron:"*/10 * * * *"});const r=await run(m.port);m.close();assert.equal(r.code,1);assert.match(r.o,/FAIL cron/);assert.ok(!existsSync(join(r.dir,"before")));rmSync(r.dir,{recursive:true,force:true});});
test("wrong binding counts fail and no snapshot is taken",async()=>{const m=await makeMock({bindings:[{type:"plain_text",name:"A",text:"x"}]});const r=await run(m.port);m.close();assert.equal(r.code,1);assert.match(r.o,/FAIL 11 bindings/);assert.ok(!existsSync(join(r.dir,"before")));rmSync(r.dir,{recursive:true,force:true});});
test("a missing protected database stops",async()=>{const m=await makeMock({dbs:DBS.slice(1)});const r=await run(m.port);m.close();assert.equal(r.code,1);assert.match(r.o,/missing: fd1c8249/);rmSync(r.dir,{recursive:true,force:true});});
test("protected count below baseline, holdouts not 3 or calendar not 0 fail",async()=>{
  for(const c of [{rejections:273},{holdouts:4},{calendar:1},{states:1}]){const m=await makeMock({counts:{holdouts:3,rejections:274,experiments:326,states:568,datasets:23,calendar:0,gov_objects:14,gov_rows:0,...c}});const r=await run(m.port);m.close();
    assert.equal(r.code,1,JSON.stringify(c)+r.o);assert.match(r.o,/FAIL protected counts/);assert.ok(!existsSync(join(r.dir,"before")));rmSync(r.dir,{recursive:true,force:true});}});
test("governance objects other than 14 fail",async()=>{const m=await makeMock({counts:{holdouts:3,rejections:274,experiments:326,states:568,datasets:23,calendar:0,gov_objects:0,gov_rows:0}});const r=await run(m.port);m.close();assert.equal(r.code,1);assert.match(r.o,/FAIL governance objects/);rmSync(r.dir,{recursive:true,force:true});});
test("CRITICAL read budget fails; CONSTRAINED passes with a note",async()=>{
  let m=await makeMock({budget:[{day:"2027-01-01",rows_read:3900000,rows_written:1}]});let r=await run(m.port);m.close();assert.equal(r.code,1);assert.match(r.o,/FAIL D1 read budget/);rmSync(r.dir,{recursive:true,force:true});
  m=await makeMock({budget:[{day:"2027-01-01",rows_read:3000000,rows_written:1}]});r=await run(m.port);m.close();assert.equal(r.code,0,r.o);assert.match(r.o,/CONSTRAINED/);rmSync(r.dir,{recursive:true,force:true});});
test("API authentication error 10000 is explained, token redacted, exit 1, nothing else requested",async()=>{
  const m=await makeMock({authFail:10000,echoToken:true});const r=await run(m.port);m.close();assert.equal(r.code,1);assert.match(r.o,/code 10000/);assert.match(r.o,/does not authorise/);assert.ok(!r.o.includes(TOKEN));assert.ok(!allText(r.dir).includes(TOKEN));
  assert.ok(!m.S.log.some(x=>x.m!=="GET"));rmSync(r.dir,{recursive:true,force:true});});
test("malformed-header errors 6003 and 6111 get a paste hint",async()=>{for(const c of [6003,6111]){const m=await makeMock({authFail:c});const r=await run(m.port);m.close();assert.equal(r.code,1);assert.match(r.o,/mis-pasted|quotes, spaces/);rmSync(r.dir,{recursive:true,force:true});}});
test("an existing 'before' folder is never overwritten",async()=>{const dir=mkdtempSync(join(tmpdir(),"pf-"));mkdirSync(join(dir,"before"));const m=await makeMock();const r=await run(m.port,{out:dir});m.close();assert.equal(r.code,1);assert.match(r.o,/already exists/);assert.ok(!existsSync(join(dir,"before",".salt")));rmSync(dir,{recursive:true,force:true});});
test("missing Time Travel bookmark fails",async()=>{const m=await makeMock({bookmark:null});const r=await run(m.port);m.close();assert.equal(r.code,1);assert.match(r.o,/FAIL Time Travel/);rmSync(r.dir,{recursive:true,force:true});});
test("a test API base that is not local is refused; without a terminal and without a test base no request is made",async()=>{
  const dir=mkdtempSync(join(tmpdir(),"pf-"));
  let r=await new Promise(res=>{const p=spawn(process.execPath,[join(TOOLS,"preflight.mjs"),ACCT,dir],{env:{...process.env,QUORUM_TEST_API_BASE:"https://evil.example"}});let o="";p.stderr.on("data",d=>o+=d);p.on("close",c=>res({c,o}));});
  assert.equal(r.c,2);assert.match(r.o,/127\.0\.0\.1/);
  const env={...process.env};delete env.QUORUM_TEST_API_BASE;env.CF_API_TOKEN=TOKEN;
  r=await new Promise(res=>{const p=spawn(process.execPath,[join(TOOLS,"preflight.mjs"),ACCT,dir],{env,stdio:["pipe","pipe","pipe"]});let o="";p.stdout.on("data",d=>o+=d);p.stderr.on("data",d=>o+=d);p.on("close",c=>res({c,o}));p.stdin.end();});
  assert.equal(r.c,1);assert.match(r.o,/no interactive terminal/);assert.ok(!r.o.includes(TOKEN));rmSync(dir,{recursive:true,force:true});});
test("bad account id is refused",async()=>{const m=await makeMock();const r=await run(m.port,{args:["not-hex"]});m.close();assert.equal(r.code,2);assert.equal(m.S.log.length,0);rmSync(r.dir,{recursive:true,force:true});});

test("--token-env with a local mock works and is not mistaken for the output folder; without a terminal or token it makes no request",async()=>{
  const m=await makeMock();const dir=mkdtempSync(join(tmpdir(),"pf-"));
  const r=await new Promise(res=>{const p=spawn(process.execPath,[join(TOOLS,"preflight.mjs"),ACCT,join(dir,"o"),"--token-env"],{env:{...process.env,QUORUM_TEST_API_BASE:"http://127.0.0.1:"+m.port,CF_API_TOKEN:TOKEN}});let o="";p.stdout.on("data",d=>o+=d);p.stderr.on("data",d=>o+=d);p.on("close",c=>res({c,o}));});
  m.close();assert.equal(r.c,0,r.o);assert.ok(existsSync(join(dir,"o","preflight-evidence.json")));rmSync(dir,{recursive:true,force:true});
  const env={...process.env};delete env.QUORUM_TEST_API_BASE;delete env.CF_API_TOKEN;
  const r2=await new Promise(res=>{const p=spawn(process.execPath,[join(TOOLS,"preflight.mjs"),ACCT,"--token-env"],{env,stdio:["pipe","pipe","pipe"],cwd:tmpdir()});let o="";p.stdout.on("data",d=>o+=d);p.stderr.on("data",d=>o+=d);p.on("close",c=>res({c,o}));p.stdin.end();});
  assert.equal(r2.c,1);assert.match(r2.o,/no interactive terminal/);});
