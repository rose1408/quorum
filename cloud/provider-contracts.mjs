// Disabled integration contracts. No account token, authorization code, or key is stored here.
// Only market data operations are implemented. Do not expose credentials in browser or logs.
function epoch(s){return typeof s==="string"&&/(?:Z|\+00:00)$/.test(s)?Date.parse(s)/1000:NaN}
function validate(rows,tf,now){if(![300,900].includes(tf)||!Array.isArray(rows)||!rows.length||rows.length>5000)throw Error("INVALID_BATCH");
 const sorted=rows.slice().sort((a,b)=>a.epoch-b.epoch);
 for(let i=0;i<sorted.length;i++){const {epoch:t,open:o,high:h,low:l,close:c}=sorted[i];if(!Number.isSafeInteger(t)||t<=0||t%tf||t+tf>now||i&&sorted[i-1].epoch>=t||![o,h,l,c].every(v=>typeof v==="number"&&Number.isFinite(v)&&v>0)||h<Math.max(o,c)||l>Math.min(o,c))throw Error("INVALID_CLOSED_CANDLE");}
 return sorted;
}
export function licensedArchive(manifest,rows,now){
 if(manifest?.provider!=="DUKASCOPY_BID"||!["XAUUSD","US30"].includes(manifest.symbol)||!["XAUUSD","USA30IDXUSD"].includes(manifest.providerSymbol)||manifest.providerSymbol!==(manifest.symbol==="US30"?"USA30IDXUSD":"XAUUSD")||manifest.priceSide!=="bid"||manifest.authorizationVerified!==true||typeof manifest.authorizationReference!=="string"||!manifest.authorizationReference.trim())throw Error("ARCHIVE_PERMISSION_OR_MAPPING_REQUIRED");
 return {provider:manifest.provider,symbol:manifest.symbol,tf:manifest.tf,rows:validate(rows,manifest.tf,now)};
}
export function ctraderConsent(clientId,redirectUri){
 if(typeof clientId!=="string"||!clientId||!/^https:\/\//.test(redirectUri))throw Error("APP_REGISTRATION_REQUIRED");
 const u=new URL("https://id.ctrader.com/my/settings/openapi/grantingaccess/");u.search=new URLSearchParams({client_id:clientId,redirect_uri:redirectUri,scope:"accounts",product:"web"});return u.href;
}
export function ctraderTrendbarRequest({accountId,symbolId,tf,from,to,viewOnly,demo,registered},id){
 if(viewOnly!==true||demo!==true||registered!==true||!Number.isSafeInteger(accountId)||accountId<=0||!Number.isSafeInteger(symbolId)||symbolId<=0||![300,900].includes(tf)||!Number.isSafeInteger(from)||!Number.isSafeInteger(to)||from>=to||from<=0||to-from>500*tf*1000||to>2147483646000||typeof id!=="string"||!id)throw Error("VIEW_ONLY_DEMO_AUTHORIZATION_REQUIRED");
 // Transport must map the verified official ProtoOAGetTrendbarsReq payload type.
 return {message:"ProtoOAGetTrendbarsReq",clientMsgId:id,payload:{ctidTraderAccountId:accountId,symbolId,period:tf===300?5:7,fromTimestamp:from,toTimestamp:to,count:500}};
}
export function parseCTraderTrendbars(p,expected,now){
 if(p?.ctidTraderAccountId!==expected.accountId||p.symbolId!==expected.symbolId||p.period!==(expected.tf===300?5:7)||!Array.isArray(p.trendbar)||p.trendbar.length>500)throw Error("CT_RESPONSE_IDENTITY");
 const rows=p.trendbar.filter(b=>Number.isSafeInteger(b.utcTimestampInMinutes)&&b.utcTimestampInMinutes*60+expected.tf<=now).map(b=>{
  const low=b.low,values=[low,b.deltaOpen,b.deltaHigh,b.deltaClose];if(!values.every(Number.isSafeInteger)||low<=0||values.slice(1).some(x=>x<0))throw Error("CT_INVALID_PRICE");
  return {epoch:b.utcTimestampInMinutes*60,open:(low+b.deltaOpen)/100000,high:(low+b.deltaHigh)/100000,low:low/100000,close:(low+b.deltaClose)/100000};
 });
 return validate(rows,expected.tf,now);
}
export function exnessCandlePath({accountId,instrument,tf,from,to,readOnly,authorized,limit}){
 if(readOnly!==true||authorized!==true||!/^[0-9]{1,20}$/.test(accountId)||!/^[A-Za-z0-9._-]{1,11}$/.test(instrument)||![300,900].includes(tf)||!Number.isSafeInteger(from)||!Number.isSafeInteger(to)||from>=to||!Number.isSafeInteger(limit)||limit<1||(to-from)/tf>Math.min(limit,500))throw Error("EXNESS_READ_ONLY_AUTHORIZATION_REQUIRED");
 return "/v1/market-data/accounts/"+accountId+"/candles?"+new URLSearchParams({instrument,price_type:"bid",timeframe:tf===300?"M5":"M15",from:new Date(from*1000).toISOString(),to:new Date(to*1000).toISOString()});
}
function b64(bytes){return btoa(String.fromCharCode(...bytes)).replace(/\+/g,"-").replace(/\//g,"_").replace(/=+$/,"")}
export async function exnessSignedGet(path,apiKey,privateKey,timestamp=Date.now()){
 if(!/^\/v1\/market-data\/accounts\/[0-9]{1,20}\/candles\?/.test(path)||typeof apiKey!=="string"||!apiKey||!Number.isSafeInteger(timestamp))throw Error("MARKET_DATA_GET_ONLY");
 const enc=new TextEncoder(),bodyHash=b64(new Uint8Array(await crypto.subtle.digest("SHA-256",new Uint8Array())));
 const data=enc.encode(JSON.stringify({api_key:apiKey,idempotency_key:"",timestamp,sign_version:1,method:"GET",path,body_hash:bodyHash}));
 const sig=new Uint8Array(await crypto.subtle.sign("Ed25519",privateKey,data));
 return {"Accept":"application/json","EXN-API-KEY":apiKey,"EXN-TIMESTAMP":String(timestamp),"EXN-DATA":b64(data),"EXN-SIGN":b64(sig),"EXN-SIGN-VERSION":"1","EXN-IDEMPOTENCY-KEY":""};
}
export function parseExnessBid(payload,tf,from,to,now){
 if(!Array.isArray(payload?.candles)||payload.candles.length>500)throw Error("EXNESS_RESPONSE_INVALID");
 const rows=payload.candles.map(b=>({epoch:epoch(b.time),open:b.open,high:b.high,low:b.low,close:b.close}));if(rows.some(b=>b.epoch<from||b.epoch>=to))throw Error("EXNESS_OUTSIDE_REQUEST_RANGE");
 return validate(rows,tf,now);
}
