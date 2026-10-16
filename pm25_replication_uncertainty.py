"""Seasonal matched-mean contrasts with shared station and separate date blocks."""
import numpy as np
import pandas as pd


def seasonal_interval(winter,summer,column,rng,replicates=500,block_days=3):
    frames=[f[np.isfinite(f[column])].copy() for f in [winter,summer]]
    result=dict(winter_n=len(frames[0]),summer_n=len(frames[1]),summer_minus_winter=np.nan,ci_low=np.nan,ci_high=np.nan,valid_replicates=0)
    if any(f.empty for f in frames):return result
    stations=sorted(set(frames[0].station_id)|set(frames[1].station_id));lookup={s:i for i,s in enumerate(stations)}
    arrays=[]
    for f in frames:
        event=pd.to_datetime(f.decision_time_utc,utc=True);control=pd.to_datetime(f.control_time,utc=True)
        origin=event.min().normalize().replace(day=1)
        eb=((event-origin).dt.total_seconds()//(86400*block_days)).to_numpy(dtype=int)
        cb=((control-origin).dt.total_seconds()//(86400*block_days)).to_numpy(dtype=int)
        blocks=np.unique(np.concatenate([eb,cb]))
        arrays.append((f[column].to_numpy(dtype=float),f.station_id.map(lookup).to_numpy(),np.searchsorted(blocks,eb),np.searchsorted(blocks,cb),len(blocks)))
    result['summer_minus_winter']=float(arrays[1][0].mean()-arrays[0][0].mean())
    if any(f.station_id.nunique()<5 for f in frames) or any(a[4]<5 for a in arrays):return result
    estimates=[];ns=len(stations)
    for _ in range(replicates):
        sw=np.bincount(rng.integers(0,ns,ns),minlength=ns);means=[]
        for vals,station,event,control,nd in arrays:
            dw=np.bincount(rng.integers(0,nd,nd),minlength=nd)
            weights=sw[station]*dw[event]*np.where(event==control,1,dw[control])
            means.append(np.average(vals,weights=weights) if weights.sum() else np.nan)
        if np.isfinite(means).all():estimates.append(means[1]-means[0])
    result['valid_replicates']=len(estimates)
    if len(estimates)>=int(.8*replicates):result['ci_low'],result['ci_high']=map(float,np.quantile(estimates,[.025,.975]))
    return result
