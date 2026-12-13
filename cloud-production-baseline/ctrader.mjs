// Quorum V11 cTrader, inactive until owner provisions approved app and explicitly enables it.
export const CT_REDIRECT="https://quorum-ai.maroseann.workers.dev/api/ctrader/callback";
const ORIGIN=new URL(CT_REDIRECT).origin;
const COOKIE="__Host-quorum-ct-state";
const enc=new TextEncoder(),dec=new TextDecoder();
const b64=a=>btoa(String.fromCharCode(...a)).replace(/\+/g,"-").replace(/\//g,"_").replace(/=+$/,"");
const unb64=s=>Uint8Array.from(atob(s.replace(/-/g,"+").replace(/_/g,"/")),c=>c.charCodeAt(0));
const random=()=>b64(crypto.getRandomValues(new Uint8Array(32)));
const sha=async s=>b64(new Uint8Array(await crypto.subtle.digest("SHA-256",enc.encode(s))));
const tokenString=s=>typeof s==="string"&&s.length>=8&&s.length<=4096&&!/[\x00-\x20]/.test(s);
const id=n=>Number.isSafeInteger(n)&&n>0;
export function configured(env){return env.QUORUM_CT_ENABLED==="yes"&&env.QUORUM_CT_LOG_REDACTION_VERIFIED==="yes"&&tokenString(env.QUORUM_CT_CLIENT_ID)&&tokenString(env.QUORUM_CT_CLIENT_SECRET)&&typeof env.QUORUM_CT_VAULT_KEY==="string"&&/^[A-Za-z0-9_-]{43}$/.test(env.QUORUM_CT_VAULT_KEY);}
async function key(env){const raw=unb64(env.QUORUM_CT_VAULT_KEY);if(raw.length!==32)throw Error("CT_VAULT_KEY_INVALID");return crypto.subtle.importKey("raw",raw,"AES-GCM",false,["encrypt","decrypt"]);}
export async function seal(value,env){const iv=crypto.getRandomValues(new Uint8Array(12));const data=await crypto.subtle.encrypt({name:"AES-GCM",iv,additionalData:enc.encode("quorum-ctrader-v1")},await key(env),enc.encode(JSON.stringify(value)));return b64(iv)+"."+b64(new Uint8Array(data));}
export async function unseal(value,env){const parts=value.split(".");if(parts.length!==2)throw Error("CT_VAULT_INVALID");return JSON.parse(dec.decode(await crypto.subtle.decrypt({name:"AES-GCM",iv:unb64(parts[0]),additionalData:enc.encode("quorum-ctrader-v1")},await key(env),unb64(parts[1]))));}
export function consentURL(clientId,state){if(!tokenString(clientId)||!/^[A-Za-z0-9_-]{43}$/.test(state))throw Error("CT_AUTH_INVALID");const u=new URL("https://id.ctrader.com/my/settings/openapi/grantingaccess/");u.search=new URLSearchParams({client_id:clientId,redirect_uri:CT_REDIRECT,scope:"accounts",product:"web",state});return u.href;}
export async function exchange(env,grant,value,fetcher=globalThis.fetch,now=Math.floor(Date.now()/1000)){
 if(!configured(env)||!["authorization_code","refresh_token"].includes(grant)||!tokenString(value))throw Error("CT_AUTH_UNAVAILABLE");
 const u=new URL("https://openapi.ctrader.com/apps/token");u.search=new URLSearchParams({grant_type:grant,client_id:env.QUORUM_CT_CLIENT_ID,client_secret:env.QUORUM_CT_CLIENT_SECRET,...(grant==="authorization_code"?{code:value,redirect_uri:CT_REDIRECT}:{refresh_token:value})});
 const abort=new AbortController(),timer=setTimeout(()=>abort.abort(),10000);
 try{const r=await fetcher(u.href,{method:grant==="authorization_code"?"GET":"POST",redirect:"manual",cache:"no-store",headers:{Accept:"application/json"},signal:abort.signal});if(!r.ok)throw Error("CT_TOKEN_HTTP");const raw=await r.text();if(raw.length>20000)throw Error("CT_TOKEN_INVALID");const p=JSON.parse(raw);if(p.errorCode||String(p.tokenType).toLowerCase()!=="bearer"||!tokenString(p.accessToken)||!tokenString(p.refreshToken)||!Number.isSafeInteger(p.expiresIn)||p.expiresIn<60||p.expiresIn>31536000)throw Error("CT_TOKEN_INVALID");return {accessToken:p.accessToken,refreshToken:p.refreshToken,expiresAt:now+p.expiresIn};}catch{throw Error("CT_TOKEN_EXCHANGE_FAILED");}finally{clearTimeout(timer);}
}
const TYPES=new Map([[2100,2101],[2149,2150],[2102,2103],[2114,2115],[2137,2138]]);
export function selectDemo(p){if(![0,"SCOPE_VIEW"].includes(p?.permissionScope)||!Array.isArray(p.ctidTraderAccount))throw Error("CT_VIEW_SCOPE_REQUIRED");const a=p.ctidTraderAccount.filter(x=>x.isLive===false&&/^deriv(?:\b|$)/i.test(x.brokerTitleShort??"")&&id(x.ctidTraderAccountId));if(a.length!==1)throw Error("CT_EXACTLY_ONE_DERIV_DEMO_REQUIRED");return a[0].ctidTraderAccountId;}
export function selectStep(p,account){if(p?.ctidTraderAccountId!==account||!Array.isArray(p.symbol))throw Error("CT_SYMBOL_RESPONSE_INVALID");const s=p.symbol.filter(x=>["step index","step index 100"].includes(String(x.symbolName??"").trim().toLowerCase())&&x.enabled===true&&id(x.symbolId));if(s.length!==1)throw Error("CT_STEP_MAPPING_REQUIRED");return s[0].symbolId;}
export function closedBars(p,account,symbol,from,to,now){
 if(p?.ctidTraderAccountId!==account)throw Error("CT_TRENDBAR_ACCOUNT");if(p.symbolId!=null&&p.symbolId!==symbol)throw Error("CT_TRENDBAR_SYMBOL");if(![5,"M5"].includes(p.period))throw Error("CT_TRENDBAR_PERIOD");if(!Array.isArray(p.trendbar)||p.trendbar.length>500)throw Error("CT_TRENDBAR_SHAPE");if(p.hasMore===true)throw Error("CT_TRENDBAR_HAS_MORE");
 const rows=[];
 for(const b of p.trendbar){const t=b.utcTimestampInMinutes*60;if(!Number.isSafeInteger(t)||t<=0||t%300||t<from||t>=to)throw Error("CT_TRENDBAR_RANGE");if(t+300>now)continue;const vals=[b.low,b.deltaOpen??0,b.deltaHigh??0,b.deltaClose??0];if(!vals.every(Number.isSafeInteger)||vals[0]<=0||vals.slice(1).some(x=>x<0)||vals[2]<Math.max(vals[1],vals[3]))throw Error("CT_TRENDBAR_PRICE");const [l,o,h,c]=vals;rows.push([t,(l+o)/100000,(l+h)/100000,l/100000,(l+c)/100000,null]);}
 rows.sort((a,b)=>a[0]-b[0]);if(!rows.length||rows.some((r,i)=>i&&rows[i-1][0]>=r[0]))throw Error("CT_TRENDBAR_EMPTY_OR_DUPLICATE");return rows;
}
// One demo socket per invocation; only fixed allowlisted read operations.
export async function demoSession(env,tokens,operation,Socket=globalThis.WebSocket){
 if(!configured(env)||!tokenString(tokens?.accessToken))throw Error("CT_DISABLED");
 let ws;try{ws=new Socket("wss://demo.ctraderapi.com:5036");}catch{throw Error("CT_SOCKET_INIT");}
 let pending=null,dead=false,seq=0,heartbeat;
 const fail=()=>{dead=true;if(pending){const p=pending;pending=null;clearTimeout(p.timer);p.reject(Error("CT_SOCKET_FAILED"));}};
 const opened=new Promise((resolve,reject)=>{const timer=setTimeout(()=>{fail();reject(Error("CT_CONNECT_TIMEOUT"));},8000);ws.addEventListener("open",()=>{clearTimeout(timer);resolve()},{once:true});ws.addEventListener("error",()=>{clearTimeout(timer);fail();reject(Error("CT_CONNECT_FAILED"))},{once:true});ws.addEventListener("close",()=>{clearTimeout(timer);fail();reject(Error("CT_CONNECT_CLOSED"))},{once:true});});
 ws.addEventListener("message",ev=>{if(typeof ev.data!=="string"||ev.data.length>1000000){fail();return;}let p;try{p=JSON.parse(ev.data);}catch{fail();return;}if(p.payloadType===51)return;if([50,2142,2147,2148,2164].includes(p.payloadType)){fail();return;}if(!pending||p.clientMsgId!==pending.id||p.payloadType!==pending.response){fail();return;}const q=pending;pending=null;clearTimeout(q.timer);q.resolve(p.payload??{});});
 function send(type,payload){if(dead||pending||!TYPES.has(type))return Promise.reject(Error("CT_READ_ONLY_PROTOCOL"));return new Promise((resolve,reject)=>{const msgId="q"+(++seq);const timer=setTimeout(()=>{fail()},6000);pending={id:msgId,response:TYPES.get(type),resolve,reject,timer};try{ws.send(JSON.stringify({clientMsgId:msgId,payloadType:type,payload}));}catch{fail();}});}
 try{await opened;heartbeat=setInterval(()=>{try{ws.send(JSON.stringify({payloadType:51,payload:{}}));}catch{fail()}},8000);await send(2100,{clientId:env.QUORUM_CT_CLIENT_ID,clientSecret:env.QUORUM_CT_CLIENT_SECRET});const accounts=await send(2149,{accessToken:tokens.accessToken}),account=selectDemo(accounts);const auth=await send(2102,{ctidTraderAccountId:account,accessToken:tokens.accessToken});if(auth.ctidTraderAccountId!==account)throw Error("CT_ACCOUNT_MISMATCH");const symbol=selectStep(await send(2114,{ctidTraderAccountId:account,includeArchivedSymbols:false}),account);if(operation.kind==="verify")return {account,symbol};if(operation.kind==="identity")return {account,symbol,login:accounts.ctidTraderAccount.find(x=>x.ctidTraderAccountId===account)?.traderLogin??null};if(operation.kind!=="history"||!Number.isSafeInteger(operation.from)||!Number.isSafeInteger(operation.to)||operation.from<=0||operation.to<=operation.from||operation.to-operation.from>500*300)throw Error("CT_HISTORY_RANGE");if(operation.account!==account||operation.symbol!==symbol)throw Error("CT_ACCOUNT_OR_SYMBOL_CHANGED");const p=await send(2137,{ctidTraderAccountId:account,symbolId:symbol,period:5,fromTimestamp:operation.from*1000,toTimestamp:operation.to*1000,count:500});if(operation.shape===true){const tb=Array.isArray(p?.trendbar)?p.trendbar:[],ts=tb.map(b=>b.utcTimestampInMinutes*60).filter(Number.isSafeInteger);return {shape:{keys:Object.keys(p??{}).sort(),bar_keys:Object.keys(tb[0]??{}).sort(),n:tb.length,has_more:p?.hasMore??null,period:p?.period??null,symbol_present:p?.symbolId!=null,first:ts.length?Math.min(...ts):null,last:ts.length?Math.max(...ts):null}};}return closedBars(p,account,symbol,operation.from,operation.to,operation.now);}finally{clearInterval(heartbeat);fail();try{ws.close(1000,"complete")}catch{}}
}
const headers={"Cache-Control":"no-store","Referrer-Policy":"no-referrer","X-Content-Type-Options":"nosniff","Content-Security-Policy":"default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"};
function reply(status,code,extra={}){return Response.json({status:code,trading_enabled:false}, {status,headers:{...headers,...extra}});}
function cookie(req){const x=req.headers.get("Cookie")??"";return x.split(";").map(s=>s.trim()).find(s=>s.startsWith(COOKIE+"="))?.slice(COOKIE.length+1)??"";}
function setCookie(state,maxAge){return COOKIE+"="+state+"; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age="+maxAge;}
export async function ctraderRoute(req,env,ctx,authorize){
 const u=new URL(req.url),path=u.pathname;
 if(!["/api/ctrader/status","/api/ctrader/start","/api/ctrader/callback"].includes(path))return null;
 if(u.origin!==ORIGIN||!await authorize(req,env,ctx))return reply(403,"OWNER_AUTH_REQUIRED");
 if(path==="/api/ctrader/status"&&req.method==="GET"){
  if(!configured(env))return reply(200,"AWAITING_APPROVAL_AND_SECURE_CONFIGURATION");
  try{const a=await env.RESEARCH_DB.prepare("SELECT status,updated_at FROM quorum_ct_vault WHERE id=1").first();return reply(200,a?.status??"AWAITING_OWNER_CONSENT");}catch{return reply(503,"CT_SCHEMA_UNAVAILABLE");}
 }
 if(!configured(env))return reply(503,"CT_DISABLED");
 const db=env.RESEARCH_DB,now=Math.floor(Date.now()/1000);
 try{
  if(path==="/api/ctrader/start"&&req.method==="POST"){
   if(req.headers.get("Origin")!==ORIGIN)return reply(403,"CT_ORIGIN_REQUIRED");
   const state=random(),hash=await sha(state);
   await db.prepare("INSERT INTO quorum_ct_oauth(id,state_hash,expires_at,used) VALUES(1,?,?,0) ON CONFLICT(id) DO UPDATE SET state_hash=excluded.state_hash,expires_at=excluded.expires_at,used=0").bind(hash,now+300).run();
   return new Response(null,{status:303,headers:{...headers,Location:consentURL(env.QUORUM_CT_CLIENT_ID,state),"Set-Cookie":setCookie(state,300)}});
  }
  if(path==="/api/ctrader/callback"&&req.method==="GET"){
   const state=u.searchParams.get("state"),code=u.searchParams.get("code"),clear={"Set-Cookie":setCookie("",0)};
   // Provider state echo is not yet live verified. Never exchange without it.
   if(!state||!/^[A-Za-z0-9_-]{43}$/.test(state)||state!==cookie(req)||!tokenString(code)||u.searchParams.has("error"))return reply(400,"CT_CALLBACK_STATE_OR_CODE_INVALID",clear);
   const claim=await db.prepare("UPDATE quorum_ct_oauth SET used=1 WHERE id=1 AND used=0 AND expires_at>=? AND state_hash=?").bind(now,await sha(state)).run();
   if(claim.meta?.changes!==1)return reply(409,"CT_CALLBACK_EXPIRED_OR_USED",clear);
   const lease=await db.prepare("INSERT INTO quorum_ct_vault(id,cipher,status,updated_at,lease_until) VALUES(1,'','AUTHORIZATION_IN_PROGRESS',?,?) ON CONFLICT(id) DO UPDATE SET status='AUTHORIZATION_IN_PROGRESS',updated_at=excluded.updated_at,lease_until=excluded.lease_until WHERE quorum_ct_vault.lease_until<=?").bind(now,now+120,now).run();
   if(lease.meta?.changes!==1)return reply(409,"CT_VAULT_BUSY",clear);
   try{
    const tokens=await exchange(env,"authorization_code",code),verified=await demoSession(env,tokens,{kind:"verify"}),cipher=await seal({...tokens,...verified},env);
    const saved=await db.prepare("UPDATE quorum_ct_vault SET cipher=?,status='VIEW_ONLY_DEMO_VERIFIED',updated_at=?,lease_until=0 WHERE id=1 AND status='AUTHORIZATION_IN_PROGRESS' AND lease_until=?").bind(cipher,now,now+120).run();
    if(saved.meta?.changes!==1)throw Error("CT_VAULT_COMMIT_FAILED");
   }catch{await db.prepare("UPDATE quorum_ct_vault SET cipher='',status='REAUTHORIZATION_REQUIRED',lease_until=0 WHERE id=1 AND status='AUTHORIZATION_IN_PROGRESS' AND lease_until=?").bind(now+120).run();return reply(503,"CT_AUTHORIZATION_NOT_COMPLETED",clear);}
   return new Response(null,{status:303,headers:{...headers,...clear,Location:"/dashboard#health"}});
  }
  return reply(405,"METHOD_NOT_ALLOWED");
 }catch{return reply(503,"CT_AUTHORIZATION_NOT_COMPLETED",{"Set-Cookie":setCookie("",0)});}
}
// Serialized token refresh. If a rotating refresh succeeds remotely but storage fails,
// require reauthorization rather than reusing the previous refresh token.
export async function withVault(env,operation,now=Math.floor(Date.now()/1000)){
 if(!configured(env))throw Error("CT_DISABLED");
 const db=env.RESEARCH_DB,lease=await db.prepare("UPDATE quorum_ct_vault SET lease_until=? WHERE id=1 AND status='VIEW_ONLY_DEMO_VERIFIED' AND lease_until<=?").bind(now+120,now).run();
 if(lease.meta?.changes!==1)throw Error("CT_VAULT_BUSY_OR_UNAUTHORIZED");
 try{const row=await db.prepare("SELECT cipher FROM quorum_ct_vault WHERE id=1").first();let t=await unseal(row.cipher,env);
  if(t.expiresAt<=now+600){await db.prepare("UPDATE quorum_ct_vault SET status='REFRESH_IN_PROGRESS' WHERE id=1").run();const next=await exchange(env,"refresh_token",t.refreshToken);t={...t,...next};await db.prepare("UPDATE quorum_ct_vault SET cipher=?,status='VIEW_ONLY_DEMO_VERIFIED',updated_at=? WHERE id=1").bind(await seal(t,env),now).run();}
  return await operation(t);
 }finally{await db.prepare("UPDATE quorum_ct_vault SET lease_until=0 WHERE id=1").run();}
}
