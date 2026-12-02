import {validSample,simulate,WARM} from "./research-v12.mjs";
// Generic V12 hypotheses only. Imported Pine parity is a separate prerequisite.
const families=new Set(["EMA_TREND","DONCHIAN","RSI_REVERSION","HULL_PULLBACK","MACD_MOMENTUM","BAND_REVERSION","STRUCTURE_BODY"]);
function validate(v){
 if(!v||!families.has(v.family)||![v.threshold,v.stop,v.target].every(x=>Number.isFinite(x)&&x>0)||!Number.isInteger(v.maxBars)||v.maxBars<1||v.maxBars>48||typeof v.mtf!=="boolean")throw Error("Invalid hypothesis");
}
export function mutations(parent){
 validate(parent);
 return ["stop","target","threshold"].flatMap(k=>[.8,1.2].map(f=>({...parent,[k]:parent[k]*f,id:parent.id+":"+k+":"+f})));
}
export function compare(rows,tf,baseline,challengers,cutoff){
 if(!validSample(rows,tf)||!Number.isInteger(cutoff)||cutoff<WARM+96||rows.length-cutoff<48||rows.length>5000||challengers.length>12)throw Error("Invalid comparison sample");
 const compact=({closed,netR,drawdown,halt})=>({closed,netR,drawdown,halt});
 const variants=[baseline,...challengers];
 variants.forEach(validate);
 const training=variants.map(v=>({variant:v,base:compact(simulate(rows,WARM,cutoff,v,tf)),stress:compact(simulate(rows,WARM,cutoff,v,tf,true))}));
 const eligible=training.slice(1).filter(x=>x.base.closed>=10&&x.stress.closed>=10&&!x.base.halt&&!x.stress.halt&&x.stress.netR>0&&x.stress.netR>training[0].stress.netR).sort((a,b)=>b.stress.netR-a.stress.netR);
 const selected=eligible[0]?.variant;
 const holdout=selected?[baseline,selected].map(v=>({id:v.id,base:compact(simulate(rows,cutoff,rows.length,v,tf)),stress:compact(simulate(rows,cutoff,rows.length,v,tf,true))})):null;
 return {training,selected:selected?.id??null,holdout,executionEnabled:false,status:"RESEARCH_ONLY"};
}
export function readiness(e){
 const required=["sourceParity","historicalPassed","stressPassed","prospectivePassed","brokerSpecsVerified","freshBrokerFeed","ownerReview"];
 const blockers=required.filter(k=>e?.[k]!==true);
 return {status:blockers.length?"NOT_READY":"REVIEW_ELIGIBLE",blockers,executionEnabled:false};
}
