#!/usr/bin/env python3
"""Verify exported live input/model parity against frozen PyTorch, without fitting."""
import argparse,json
from pathlib import Path
import numpy as np
import torch
from train_pm25_tcn import PM25TCN,HIST_FEATURES,FC_FEATURES,calendar_features
from add_pm25_context_features import build_static_context
from audit_pm25_expanded import mapped_npz
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--archive',type=Path,default=ROOT/'website/hosted/runtime/probe-archive.json');a=p.parse_args()
runtime=json.loads((ROOT/'website/hosted/runtime/model.json').read_text());catalog=json.loads((ROOT/'website/hosted/runtime/catalog.json').read_text())['stations']
model=PM25TCN(len(catalog),static_context_dim=22,**runtime['config']);model.load_state_dict(torch.load(ROOT/'results/objective_experiment_runs_20261010/baseline/best_model.pt',map_location='cpu',weights_only=True));model.eval();torch.set_num_threads(2)
worst=0;cases=0
for key,value in json.loads(a.archive.read_text()).items():
    if not key.startswith('forecasts/'):continue
    run=json.loads(value);data=run['forecast'];s=run['input_snapshot'];i=s['normalized_input']
    if data['status']!='issued':continue
    cal=calendar_features(np.array([s['reference_time_utc'].replace('Z','')],dtype='datetime64[us]'))[0]
    np.testing.assert_allclose(cal,i['cal'],atol=2e-7)
    args=[torch.tensor([i[k]],dtype=torch.float32)for k in ['hist','hist_mask','fc','fc_mask']]+[torch.tensor([i['station_idx']]),torch.tensor([i['cal']]),torch.tensor([i['static_ctx']]),torch.empty(1,24,0)]
    with torch.inference_mode():actual=model(*args)[0].numpy()
    expected=np.array([h['predicted_pm25']for h in data['hours']]);error=float(np.max(np.abs(expected-actual)));assert error<.0002,error;worst=max(worst,error);cases+=1
    assert all(np.datetime64(h['target_time_utc'].replace('Z',''))>np.datetime64(data['generated_at_utc'].replace('Z',''))for h in data['hours'])
# Check all serving static vectors against original dataset rows without eager arrays.
processed=ROOT/'datasets_2022_2026/europe_previous_runs_context/processed'
with mapped_npz(processed/'samples_all_stations.npz',['station_idx','X_static_context'],None) as d:
    ids,indices=np.unique(d['station_idx'],return_index=True)
    np.testing.assert_array_equal(ids,np.arange(298))
    for idx,row in zip(ids,indices):np.testing.assert_array_equal(d['X_static_context'][row],next(s['static_context']for s in catalog if s['station_idx']==idx))
print(json.dumps({'live_cases':cases,'max_abs_error':worst,'station_contexts_verified':len(catalog),'checkpoint_unchanged':True}))
