// Builds dist/worker.single.mjs: worker.mjs with rules.mjs, stepq.mjs, us30.mjs, rule-runner.mjs and the VTA paper tests inlined, for editors that cannot add new module files.
import {readFileSync,writeFileSync,mkdirSync} from "node:fs";
const rd=f=>readFileSync(new URL(f,import.meta.url),"utf8");
const strip=s=>s.replace(/^import [^\n]*\n/gm,"").replace(/^export (async function|function|const|class|let)/gm,"$1");
const worker=rd("./worker.mjs").replace(/^import \{evaluateRules,ruleSpecs\} from "\.\/rule-runner\.mjs";\n/m,"").replace(/^import \{evaluateVta,vtaSpecs\} from "\.\/vta-runner\.mjs";\n/m,"").replace(/^import \{registerHypothesis,promotionGate(?:,registerStatic)?\} from "\.\/governance\.mjs";\n/m,"").replace(/^import \{run as runNews\} from "\.\/news-core\.mjs";\n/m,"").replace(/^import \{advisoryData,answerQuestion,ADVISORY_PAGE,refreshLive\} from "\.\/advisory\.mjs";\n/m,"").replace(/^import \{STRATEGIES,strategyPine\} from "\.\/strategies\.mjs";\n/m,"").replace(/^import \{homeData,HOME_PAGE\} from "\.\/home\.mjs";\n/m,"").replace(/^import \{calendarForEpoch(,calendarFor)?\} from "\.\/session-calendar\.mjs";\n/m,"").replace(/^import \{labRoute\} from "\.\/lab\.mjs";\n/m,"").replace(/^import \{appRoute,APP_PAGE\} from "\.\/app\.mjs";\n/m,"");
const lines=worker.split("\n");
let last=-1; lines.forEach((l,i)=>{if(/^import /.test(l))last=i;});
const parts=["session-calendar","rules","stepq","us30","rule-runner"];   // dependency order
// news-core has generic names (run, key); wrap it so they cannot collide with the worker's own.
const newsSrc=strip(rd("./news-core.mjs"));
const newsBlock="// ---- inlined from news-core.mjs ----\nconst NewsCore=(()=>{\n"+newsSrc+"\nreturn {run};\n})();\nconst runNews=NewsCore.run;\n";
const advSrc=strip(rd("./advisory.mjs"));
const advBlock="// ---- inlined from advisory.mjs ----\nconst AdvisoryCore=(()=>{\n"+advSrc+"\nreturn {advisoryData,answerQuestion,ADVISORY_PAGE,refreshLive};\n})();\nconst {advisoryData,answerQuestion,ADVISORY_PAGE,refreshLive}=AdvisoryCore;\n";
const stratBlock="// ---- inlined from strategies.mjs ----\n"+strip(rd("./strategies.mjs"))+"\n";
const homeBlock="// ---- inlined from home.mjs ----\n"+strip(rd("./home.mjs"))+"\n";
const labBlock="// ---- inlined from lab.mjs ----\nconst LabCore=(()=>{\n"+strip(rd("./lab.mjs"))+"\nreturn {labRoute};\n})();\nconst {labRoute}=LabCore;\n";
const appBlock="// ---- inlined from app.mjs ----\nconst AppCore=(()=>{\n"+strip(rd("./app.mjs"))+"\nreturn {appRoute,APP_PAGE};\n})();\nconst {appRoute,APP_PAGE}=AppCore;\n";
// vta.mjs reuses generic names (ema, rma, trueRange): its own scope, like news-core.
const vtaBlock="// ---- inlined from vta.mjs and vta-runner.mjs ----\nconst VtaCore=(()=>{\n"+strip(rd("./vta.mjs"))+"\n"+strip(rd("./vta-runner.mjs"))+"\nreturn {evaluateVta,vtaSummary,vtaSpecs};\n})();\nconst {evaluateVta,vtaSummary,vtaSpecs}=VtaCore;\n";
const govBlock="// ---- inlined from governance.mjs ----\nconst GovCore=(()=>{\n"+strip(rd("./governance.mjs"))+"\nreturn {registerHypothesis,promotionGate,registerStatic};\n})();\nconst {registerHypothesis,promotionGate,registerStatic}=GovCore;\n";
const inlined=parts.map(n=>"// ---- inlined from "+n+".mjs ----\n"+strip(rd("./"+n+".mjs"))).join("\n")+"\n"+newsBlock+advBlock+stratBlock+homeBlock+labBlock+appBlock+vtaBlock+govBlock;
lines.splice(last+1,0,inlined);
const out=process.env.QUORUM_BUNDLE_OUT; // tests build to a temp path to compare against the committed artifact
if(out)writeFileSync(out,lines.join("\n"));
else{mkdirSync(new URL("./dist/",import.meta.url),{recursive:true});
writeFileSync(new URL("./dist/worker.single.mjs",import.meta.url),lines.join("\n"));}
console.log("ok");
