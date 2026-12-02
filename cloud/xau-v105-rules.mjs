// Research-only decision kernel. Inputs must be confirmed, independently computed indicators.
// Source SHA256: 9bf23fa6fe4ff1d174ac50a69b3fd3cbce5f298c782e7b493c9c9784509865d9
export const defaults=Object.freeze({minADX:18,useADX:true,useRSI:true,minAtr:0,maxAtr:0,newsMode:true,newsAtrRatio:1.8,newsBarRatio:1.5,newsMaxBarRatio:3.5,newsMinBody:.55,newsCooldown:8,stopMult:1.5,newsStopMult:2,tp1Mult:1.3,tp1Percent:75,runnerATR:3.5,useStrongADX:false,strongADX:25,useEMAGap:false,emaGapATR:.3,useVolRegime:false,regimeMin:.75,regimeMax:2.25});
export function decide(f,p=defaults){
 const keys=["open","high","low","close","atr","emaFast","emaSlow","htfClose","htfEMA","adx","diPlus","diMinus","rsi","baseATR","prevHigh","prevLow","utStop","priorClose","priorUTStop","barIndex"];
 if(!f.confirmed||!f.htfConfirmed||!f.inDate||!f.flat||!keys.every(k=>Number.isFinite(f[k]))||f.atr<=0||f.high<f.low||f.baseATR<=0)return null;
 if(f.lastNewsEntryBar!=null&&!Number.isSafeInteger(f.lastNewsEntryBar))return null;
 const range=f.high-f.low,body=range>0?Math.abs(f.close-f.open)/range:0;
 const vol=(p.minAtr===0||f.atr>=p.minAtr)&&(p.maxAtr===0||f.atr<=p.maxAtr);
 const regime=(!p.useStrongADX||f.adx>=p.strongADX)&&(!p.useEMAGap||Math.abs(f.emaFast-f.emaSlow)/f.atr>=p.emaGapATR)&&(!p.useVolRegime||(f.regimeBaselineATR>0&&f.atr/f.regimeBaselineATR>=p.regimeMin&&f.atr/f.regimeBaselineATR<=p.regimeMax));
 if(!vol||!regime)return null;
 const expansion=p.newsMode&&f.atr>=f.baseATR*p.newsAtrRatio&&range>=f.baseATR*p.newsBarRatio&&range<=f.baseATR*p.newsMaxBarRatio&&body>=p.newsMinBody&&(f.lastNewsEntryBar==null||f.barIndex-f.lastNewsEntryBar>p.newsCooldown);
 for(const side of [1,-1]){
 const trend=side*(f.emaFast-f.emaSlow)>0&&side*(f.close-f.emaFast)>0&&side*(f.htfClose-f.htfEMA)>0;
 const momentum=(!p.useADX||(f.adx>=p.minADX&&side*(f.diPlus-f.diMinus)>0))&&(!p.useRSI||side*(f.rsi-50)>0);
 if(!trend||!momentum)continue;
 const normal=side*(f.close-f.utStop)>0&&side*(f.priorClose-f.priorUTStop)<=0;
 const breakout=expansion&&side*(f.close-f.open)>0&&side*(f.close-(side===1?f.prevHigh:f.prevLow))>0;
 if(normal||breakout)return {side,origin:normal?(breakout?"BOTH":"TREND"):"BREAKOUT",entryATR:f.atr,stopMult:normal?p.stopMult:p.newsStopMult,executionEnabled:false};
 }
 return null;
}
