// Builds dist/worker.single.mjs: worker.mjs with rules.mjs, stepq.mjs, us30.mjs and rule-runner.mjs inlined, for editors that cannot add new module files.
import {readFileSync,writeFileSync,mkdirSync} from "node:fs";
const rd=f=>readFileSync(new URL(f,import.meta.url),"utf8");
const strip=s=>s.replace(/^import [^\n]*\n/gm,"").replace(/^export (async function|function|const|class|let)/gm,"$1");
const worker=rd("./worker.mjs").replace(/^import \{evaluateRules\} from "\.\/rule-runner\.mjs";\n/m,"");
const lines=worker.split("\n");
let last=-1; lines.forEach((l,i)=>{if(/^import /.test(l))last=i;});
const parts=["rules","stepq","us30","rule-runner"];   // dependency order
const inlined=parts.map(n=>"// ---- inlined from "+n+".mjs ----\n"+strip(rd("./"+n+".mjs"))).join("\n")+"\n";
lines.splice(last+1,0,inlined);
mkdirSync(new URL("./dist/",import.meta.url),{recursive:true});
writeFileSync(new URL("./dist/worker.single.mjs",import.meta.url),lines.join("\n"));
console.log("ok");
