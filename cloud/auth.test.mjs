import test from "node:test";
import assert from "node:assert/strict";
import {ownerAuthorized} from "./worker.mjs";
const env={QUORUM_ACCESS_ISSUER:"https://test-team.cloudflareaccess.com",QUORUM_ACCESS_AUD:"test-audience",QUORUM_OWNER_EMAIL:"owner@example.test"};
const keys=await crypto.subtle.generateKey({name:"RSASSA-PKCS1-v1_5",modulusLength:2048,publicExponent:new Uint8Array([1,0,1]),hash:"SHA-256"},true,["sign","verify"]);
const jwk={...await crypto.subtle.exportKey("jwk",keys.publicKey),kid:"test-key"};
const b64=x=>Buffer.from(x).toString("base64url");
async function token(overrides={},header={}){
 const h=b64(JSON.stringify({alg:"RS256",kid:"test-key",...header}));
 const p=b64(JSON.stringify({iss:env.QUORUM_ACCESS_ISSUER,aud:[env.QUORUM_ACCESS_AUD],email:env.QUORUM_OWNER_EMAIL,exp:Math.floor(Date.now()/1000)+300,...overrides}));
 const sig=await crypto.subtle.sign("RSASSA-PKCS1-v1_5",keys.privateKey,new TextEncoder().encode(h+"."+p));
 return h+"."+p+"."+b64(sig);
}
const req=t=>new Request("https://example.test/api/research",{headers:{"Cf-Access-Jwt-Assertion":t}});
const fetchKeys=async(url,opts)=>{assert.equal(url,env.QUORUM_ACCESS_ISSUER+"/cdn-cgi/access/certs");assert.equal(opts.redirect,"error");return Response.json({keys:[jwk]})};
test("signed owner JWT succeeds",async()=>assert.equal(await ownerAuthorized(req(await token()),env,fetchKeys),true));
test("wrong issuer audience owner or expiry denied",async()=>{for(const p of [{iss:"https://wrong.test"},{aud:["wrong"]},{email:"other@example.test"},{exp:1}])assert.equal(await ownerAuthorized(req(await token(p)),env,fetchKeys),false)});
test("tampered signature and missing JWKS denied",async()=>{const t=await token();const [h,p,s]=t.split(".");const bytes=Buffer.from(s,"base64url");bytes[0]^=1;assert.equal(await ownerAuthorized(req(h+"."+p+"."+b64(bytes)),env,fetchKeys),false);assert.equal(await ownerAuthorized(req(t),env,async()=>Response.json({keys:[]})),false)});
