#!/usr/bin/env python3
"""Compare frozen development arms only. Never read confirmation predictions."""
import argparse,json
from pathlib import Path
import numpy as np
import pandas as pd
from audit_pm25_expanded import mapped_npz,require,manifest
from pm25_objective_metrics import validation_diagnostics


def decision_gates(base,weighted,criteria):
    a=base.set_index(['dimension','group']);b=weighted.set_index(['dimension','group']);x=a.loc[('all','all')];y=b.loc[('all','all')]
    high_gain=1-y.high_mae_25/x.high_mae_25 if x.high_mae_25>0 else np.nan
    mae_cost=y.mae/x.mae-1 if x.mae>0 else np.nan
    false_alarm_cost=y.false_alarm_rate_25-x.false_alarm_rate_25
    gates=dict(high25_mae_gain=high_gain>=criteria['pooled_high25_mae_relative_improvement_min'],global_mae_cost=mae_cost<=criteria['global_mae_relative_increase_max'],false_alarm_cost=false_alarm_cost<=criteria['false_alarm_rate25_absolute_increase_max'])
    recall_gain=y.recall_25-x.recall_25
    gates['pooled_recall_gain']=bool(np.isfinite(recall_gain) and recall_gain>=criteria['pooled_recall25_absolute_gain_min'])
    for season in ['winter','summer']:
        aa=a.loc[('season',season),'recall_25'];bb=b.loc[('season',season),'recall_25'];gates[season+'_recall_no_decrease']=bool(np.isfinite(aa) and np.isfinite(bb) and bb>=aa)
    return dict(high25_mae_relative_gain=float(high_gain),pooled_recall25_absolute_gain=float(recall_gain),global_mae_relative_cost=float(mae_cost),false_alarm_rate25_absolute_cost=float(false_alarm_cost),gates={k:bool(v) for k,v in gates.items()},passed_all=all(gates.values()),interpretation='Development screening, not statistical proof or test confirmation; another paired seed required for a strong claim.')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--prepared-dir',type=Path,required=True);p.add_argument('--runs-dir',type=Path,required=True);p.add_argument('--out-dir',type=Path,required=True)
    args=p.parse_args();require(not args.out_dir.exists(),'Comparison exists');protocol=json.loads((args.prepared_dir/'protocol.json').read_text());split=json.loads((args.prepared_dir/'split.json').read_text());dataset=Path(protocol['dataset']);proc=dataset/'processed'
    arrays={};configs=[];tables=[];provenance=[manifest(args.prepared_dir/'protocol.json'),manifest(args.prepared_dir/'split.json')]
    index=pd.read_csv(proc/'sample_index.csv',usecols=['decision_time_utc']);times=pd.to_datetime(index.decision_time_utc,utc=True).dt.tz_localize(None).to_numpy()
    selected=np.flatnonzero((times>=np.datetime64(split['val_start']))&(times<=np.datetime64(split['val_end'])))
    require(len(selected)==split['val_samples'],'Validation cohort changed')
    with mapped_npz(proc/'samples_all_stations.npz',['y','y_mask','t0','station_idx'],Path('/tmp')) as d:
        for name,weight in protocol['arms'].items():
            run=args.runs_dir/name;summary=json.loads((run/'summary.json').read_text());config=summary['config'];configs.append(config)
            require(summary.get('test_evaluated') is False and summary['test'] is None and config['development_only'],'Run evaluated confirmation')
            require(config['elevated_weight']==weight and config['elevated_threshold']==protocol['target_threshold'],'Arm objective mismatch')
            require(config['seed']==protocol['seed'] and config['loss']=='huber' and config['huber_delta']==protocol['huber_delta'],'Protocol seed/loss mismatch')
            require(config['context_mode']=='static' and config['forecast_inputs']=='full','Protocol inputs mismatch')
            require(Path(config['dataset_dir']).resolve()==dataset.resolve(),'Protocol dataset mismatch')
            require(json.loads((run/'split.json').read_text())==split,'Split mismatch')
            with np.load(run/'validation_predictions.npz',allow_pickle=False) as z:arr={k:z[k] for k in z.files}
            for k,expected in [('y_val',d['y'][selected]),('y_val_mask',d['y_mask'][selected]),('t0_val',d['t0'][selected]),('station_idx_val',d['station_idx'][selected])]:require(np.array_equal(arr[k],expected,equal_nan=True),'Validation alignment mismatch: '+k)
            require(np.array_equal(arr['t0_val'],times[selected]),'Index time mismatch');require(arr['pred_tcn'].shape==arr['y_val'].shape and np.isfinite(arr['pred_tcn']).all(),'Invalid predictions')
            arrays[name]=arr;table=validation_diagnostics(arr['y_val'],arr['pred_tcn'],arr['y_val_mask'],arr['t0_val'],arr['issue_pm25']);table['arm']=name;tables.append(table)
            provenance.extend([manifest(run/f) for f in ['summary.json','validation_predictions.npz','scalers.json','split.json']])
        for key in ['issue_pm25','issue_age_hours']:require(np.array_equal(arrays['baseline'][key],arrays['weighted'][key],equal_nan=True),'Baseline observations differ')
    differing={k for k in set(configs[0])|set(configs[1]) if configs[0].get(k)!=configs[1].get(k)}
    require(differing<= {'out_dir','elevated_weight'},'Uncontrolled config differences: '+str(differing))
    require((args.runs_dir/'baseline'/'scalers.json').read_bytes()==(args.runs_dir/'weighted'/'scalers.json').read_bytes(),'Training scalers differ')
    result=decision_gates(tables[0],tables[1],protocol['decision_gates']);out=args.out_dir;out.mkdir(parents=True)
    pd.concat(tables).to_csv(out/'validation_comparison.csv',index=False);(out/'decision.json').write_text(json.dumps(result,indent=2))
    (out/'provenance.json').write_text(json.dumps(provenance,indent=2));(out/'report.md').write_text('# Development-only objective comparison\n\n'+pd.concat(tables)[['arm','dimension','group','valid_hours','mae','high_mae_25','recall_25','false_alarm_rate_25']].to_string(index=False)+'\n\n```json\n'+json.dumps(result,indent=2)+'\n```\n\nNo test predictions read. Future-defined rise strata are retrospective. One paired seed is exploratory.\n')
    print(json.dumps(result,indent=2))

if __name__=='__main__':main()
