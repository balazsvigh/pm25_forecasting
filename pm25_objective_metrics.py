"""Validation diagnostics from predictions; future-defined strata are retrospective."""
import numpy as np
import pandas as pd


def validation_diagnostics(y,pred,mask,times,baseline):
    y=np.asarray(y);pred=np.asarray(pred);baseline=np.asarray(baseline)
    label_good=(mask>.5)&np.isfinite(y)
    good=label_good&np.isfinite(pred)
    months=pd.DatetimeIndex(times).month.to_numpy()
    seasons=np.array(['winter' if m in [12,1,2] else 'spring' if m in [3,4,5] else 'summer' if m in [6,7,8] else 'autumn' for m in months])
    peak=np.max(np.where(label_good,y,-np.inf),axis=1)
    rise=np.isfinite(baseline)&np.isfinite(peak)&(peak-baseline>=np.maximum(3,.25*np.maximum(baseline,1)))
    rows=[]
    for dimension,group,selected in [('all','all',np.ones(len(y),bool))]+[('season',s,seasons==s) for s in ['winter','spring','summer','autumn']]+[('rise','rise',rise),('rise','nonrise',np.isfinite(baseline)&np.isfinite(peak)&~rise)]:
        v=good&selected[:,None];err=(pred.astype(float)-y)[v];n=int(v.sum())
        rec=dict(dimension=dimension,group=group,station_days=int(selected.sum()),valid_hours=n,mae=float(np.abs(err).mean()) if n else np.nan,bias=float(err.mean()) if n else np.nan,
                 rmse=float(np.sqrt(np.square(err).mean())) if n else np.nan,missing_issue_baselines=int((selected&~np.isfinite(baseline)).sum()))
        rec['missing_prediction_hours']=int((selected[:,None]&label_good&~np.isfinite(pred)).sum())
        has=selected&label_good.any(1);ix=np.flatnonzero(has);h=np.argmax(np.where(label_good,y,-np.inf),axis=1)[ix]
        finite=np.isfinite(pred[ix,h]);ix=ix[finite];h=h[finite]
        e=pred[ix,h].astype(float)-y[ix,h]
        rec.update(peak_days=len(ix),peak_mae=float(np.abs(e).mean()) if len(e) else np.nan,peak_bias=float(e.mean()) if len(e) else np.nan,peak_under_by10=float((e<=-10).mean()) if len(e) else np.nan)
        for t in [15,25,35,50]:
            high=v&(y>=t);warning=pred>=t;tp=int((high&warning).sum());fn=int((high&~warning).sum());fp=int((v&(y<t)&warning).sum());tn=int((v&(y<t)&~warning).sum())
            he=(pred.astype(float)-y)[high]
            onset=high&np.isfinite(baseline[:,None])&(baseline[:,None]<t)
            rec.update({f'{k}_{t}':value for k,value in dict(tp=tp,fn=fn,fp=fp,tn=tn,high_hours=int(high.sum()),high_mae=float(np.abs(he).mean()) if len(he) else np.nan,
                high_bias=float(he.mean()) if len(he) else np.nan,recall=tp/(tp+fn) if tp+fn else np.nan,precision=tp/(tp+fp) if tp+fp else np.nan,false_alarm_rate=fp/(fp+tn) if fp+tn else np.nan,
                post_issue_high_hours=int(onset.sum()),post_issue_recall=float((onset&warning).sum()/onset.sum()) if onset.any() else np.nan).items()})
        rows.append(rec)
    return pd.DataFrame(rows)
