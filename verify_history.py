"""Offline replay of production signal function against phase2. Run beside original archives and backtest_optimus_research.py."""
import numpy as np
import pandas as pd
import backtest_optimus_research as b
from persistence_strategy import Candle, signal, quantity, HOUR
count=mismatches=signals=0; trades=[]
for sym,v in b.D.items():
 t,op,hi,lo,cl,ok,bound,last,flip,ph,pd_,feat,ref,dc,cal=v
 c,h,l=map(pd.Series,[cl,hi,lo]);r=np.log(c).diff();s=np.sign(r);path=r.abs().rolling(12).sum();er=r.rolling(12).sum().abs()/path.replace(0,np.nan)
 overlap=(np.minimum(h,h.shift())-np.maximum(l,l.shift())).clip(lower=0)/(np.maximum(h,h.shift())-np.minimum(l,l.shift())).replace(0,np.nan)
 valid=(r.rolling(24).sum().notna() & er.notna() & er.shift(12).notna() & overlap.rolling(12,min_periods=6).mean().notna() & ((h-l).rolling(12).mean()>0) & (h.rolling(12).max()>l.rolling(12).min())).shift(1,fill_value=False).to_numpy() & np.isfinite(feat['relative'])
 p=s.rolling(12).mean().shift(1).to_numpy();rev=((s*s.shift())<0).rolling(12).mean().shift(1).to_numpy()
 expected=np.where(valid & (abs(p)>=.33)&(rev<=.33)&(feat['relative']>=1),np.sign(p),0)
 data=[Candle(int(a)*HOUR,float(o),float(h),float(l),float(c)) for a,o,h,l,c in zip(t,op,hi,lo,cl)]
 actual=np.zeros(len(t))
 for i in np.flatnonzero(ok&bound):
  count+=1
  a=signal(data[max(0,i-699):i+1],int(t[i])*HOUR)
  actual[i]=0 if a is None or a.side is None else (1 if a.side=='Buy' else -1)
  mismatches+=actual[i]!=expected[i];signals+=actual[i]!=0
 q=quantity(b.qty[sym]);fee=.00055
 for start,end in b.periods:
  a=np.searchsorted(t,start);bb=np.searchsorted(t,end);pos=None
  for i in range(a,bb):
   if not ok[i]:continue
   stamp=int(t[i]);price=op[i]
   if pos:
    side,entry,sl,tp,ent=pos;stop=(price-sl)*side<=0;take=(price-tp)*side>=0
    if stop or take or stamp-ent>=24:
     px=tp if take else price;trades.append((stamp,sym,'T',side,ent,0,(px-entry)*side*q-fee*q*(px+entry),'exit'));pos=None;continue
   if pos is None and bound[i] and actual[i]!=0:
    side=int(actual[i]);sl=ref[i]-side*150/q;tp=ref[i]+side*150/q
    if (price-sl)*side<=0 or (tp-price)*side<=0:continue
    pos=(side,price,sl,tp,stamp)
   if pos:
    side,entry,sl,tp,ent=pos;stop=lo[i]<=sl if side==1 else hi[i]>=sl;take=hi[i]>=tp if side==1 else lo[i]<=tp
    if stop or take:
     px=sl if stop else tp;trades.append((stamp+1,sym,'T',side,ent,0,(px-entry)*side*q-fee*q*(px+entry),'exit'));pos=None
  if pos and bb>a:
   side,entry,sl,tp,ent=pos;px=cl[bb-1];trades.append((int(t[bb-1]+1),sym,'T',side,ent,0,(px-entry)*side*q-fee*q*(px+entry),'end'))
print('boundaries',count,'signals',signals,'mismatches',mismatches)
print('replay',b.metrics(trades))
