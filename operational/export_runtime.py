#!/usr/bin/env python3
"""Export a trusted frozen TCN for private CPU serving. Never fits or reads tensors."""
import argparse, base64, csv, hashlib, json
from pathlib import Path
import numpy as np
import torch
from add_pm25_context_features import build_static_context
from train_pm25_tcn import PM25TCN, HIST_FEATURES, FC_FEATURES
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]
def export(run, processed, output):
    summary=json.loads((run/'summary.json').read_text()); cfg=summary['config']
    if summary['context_mode']!='static' or cfg['forecast_inputs']!='full':
        raise ValueError('Only the frozen static/full reference is supported')
    checkpoint=run/'best_model.pt'; digest=hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    weights=torch.load(checkpoint,map_location='cpu',weights_only=True)
    stations=pd.read_csv(processed/'stations.csv',keep_default_na=False)
    if stations.station_id.duplicated().any() or sorted(stations.station_idx_global)!=list(range(len(stations))):
        raise ValueError('Station mapping must be globally unique and contiguous')
    vectors,names,_=build_static_context(stations[['station_idx_global']],stations)
    expected=json.loads((processed/'context_feature_names.json').read_text())['X_static_context']
    if names!=expected or weights['station_emb.weight'].shape[0]!=len(stations):raise ValueError('Context/embedding mismatch')
    metadata={}; wanted=set(stations.station_id)
    with (ROOT/'cache/eea/metadata.csv').open() as f:
        for r in csv.DictReader(f):
            sid=r['Air Quality Station EoI Code']
            if sid in wanted and r['Municipality'].strip() and int(r['Year'])>=metadata.get(sid,(0,None))[0]:
                metadata[sid]=(int(r['Year']),r)
    reviewed=json.loads((ROOT/'website/places.json').read_text())['stations']
    catalog=[]
    for i,r in stations.iterrows():
        sid=r.station_id; meta=metadata.get(sid,(0,{}))[1]
        name=str(r.station_name).strip('"')
        city=meta.get('Municipality','').strip() or name
        public=dict(station_id=sid,station_idx=int(r.station_idx_global),country=r.country,
                    latitude=float(r.lat),longitude=float(r.lon),name=name,site_name=name,city=city,
                    city_source='EEA municipality' if meta else 'station name; municipality unavailable',
                    static_context=vectors[i].tolist())
        public.update(reviewed.get(sid,{}));catalog.append(public)
    tensors={k:dict(shape=list(v.shape),data=base64.b64encode(v.detach().numpy().astype('<f4').tobytes()).decode()) for k,v in weights.items()}
    scalers=json.loads((run/'scalers.json').read_text())
    runtime=dict(schema_version='1.0.0',checkpoint_sha256=digest,
      model_version=f'tcn-static-unweighted-dev-20261010-epoch{summary["best_epoch"]}-{digest[:12]}',
      config={k:cfg[k] for k in ['channels','levels','kernel_size','station_emb_dim','dropout']},
      hist_features=HIST_FEATURES,fc_features=FC_FEATURES,static_features=names,scalers=scalers,tensors=tensors)
    output.mkdir(parents=True,exist_ok=True)
    (output/'model.json').write_text(json.dumps(runtime,separators=(',',':')))
    (output/'catalog.json').write_text(json.dumps(dict(schema_version='1.0.0',model_version=runtime['model_version'],stations=catalog),ensure_ascii=False,separators=(',',':')))
    # Independent PyTorch oracle: missing masks, nonzero contexts, all 298 embeddings.
    torch.set_num_threads(2); torch.manual_seed(617)
    model=PM25TCN(len(stations),static_context_dim=len(names),**runtime['config']);model.load_state_dict(weights);model.eval()
    cases=[]
    for sid in [0,85,180,297]:
        h=torch.randn(1,48,10); hm=(torch.rand(1,48,10)>.2).float();fc=torch.randn(1,24,6);fm=(torch.rand(1,24,6)>.3).float()
        cal=torch.tensor([[.3,-.6,.8660254,-.5]]);static=torch.randn(1,22);empty=torch.empty(1,24,0)
        args=[h,hm,fc,fm,torch.tensor([sid]),cal,static,empty]
        with torch.inference_mode():pred=model(*args)[0].tolist()
        cases.append(dict(hist=h[0].tolist(),hist_mask=hm[0].tolist(),fc=fc[0].tolist(),fc_mask=fm[0].tolist(),station_idx=sid,cal=cal[0].tolist(),static_ctx=static[0].tolist(),expected=pred))
    (output/'parity.json').write_text(json.dumps(cases))
    print(json.dumps(dict(stations=len(catalog),model_version=runtime['model_version'],model_bytes=(output/'model.json').stat().st_size,missing_municipalities=sum(x['city_source'].startswith('station') for x in catalog))))
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',type=Path,default=ROOT/'results/objective_experiment_runs_20261010/baseline');p.add_argument('--processed',type=Path,default=ROOT/'datasets_2022_2026/europe_previous_runs_context/processed');p.add_argument('--output',type=Path,default=ROOT/'website/hosted/runtime');a=p.parse_args();export(a.run,a.processed,a.output)
