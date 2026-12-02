// Pure research price rules; not a fill simulator or broker order interface.
export function initialExitPrices(side,fill,signalATR,stopMultiple,tp1Multiple=1.3){
 if(![1,-1].includes(side)||![fill,signalATR,stopMultiple,tp1Multiple].every(x=>Number.isFinite(x)&&x>0))throw Error("Invalid exit inputs");
 return {entryStop:fill-side*signalATR*stopMultiple,entryTP1:fill+side*signalATR*tp1Multiple,runnerStop:fill-side*signalATR*stopMultiple,bestPrice:fill,tp1Filled:false};
}
export function advanceRunner(state,{side,fill,priorATR,high,low,runnerATR=3.5,moveBE=true,trailImmediately=true}){
 if(![1,-1].includes(side)||![fill,priorATR,high,low,runnerATR,state.bestPrice,state.runnerStop].every(x=>Number.isFinite(x)&&x>0)||high<low)throw Error("Invalid runner inputs");
 let stop=state.runnerStop;
 if(trailImmediately||state.tp1Filled){
 let candidate=state.bestPrice-side*priorATR*runnerATR;
 if(moveBE&&state.tp1Filled)candidate=side===1?Math.max(candidate,fill):Math.min(candidate,fill);
 stop=side===1?Math.max(stop,candidate):Math.min(stop,candidate);
 }
 return {...state,runnerStop:stop,bestPrice:side===1?Math.max(state.bestPrice,high):Math.min(state.bestPrice,low)};
}
