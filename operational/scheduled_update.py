#!/usr/bin/env python3
"""Deterministic PM2.5 scheduler entrypoint. Standard library; no agent or training.

Supply PM25_UPDATE_KEY through the runner's secret environment. Run every hour
with --task auto, or use separate measurements/preissue timers. Reports are
uniquely named and retained even when a provider or the update process fails.
"""
import argparse
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

try:
    from .run_hosted import forecast_window_open
except ImportError:
    from run_hosted import forecast_window_open

UTC=dt.timezone.utc
ROOT=Path(__file__).resolve().parents[1]

def plan_run(task,now):
    if now.tzinfo is None:raise ValueError('Timezone-aware time required')
    now=now.astimezone(UTC)
    task=('preissue'if now.hour==7 else'measurements')if task=='auto'else task
    if task=='preissue':
        if not forecast_window_open('preissue',now):raise ValueError('Pre-08 capture window missed; no backdating or late daily issue')
        issue=now.replace(hour=8,minute=0,second=0,microsecond=0)
        return {'task':task,'arguments':['--run','--mode','preissue'],
                'reference_time_utc':issue.isoformat(),'timeout_seconds':min(2400,int((issue-now).total_seconds()))}
    if task=='measurements':return {'task':task,'arguments':['--collect'],'timeout_seconds':2400}
    if task=='smoke':return {'task':task,'arguments':['--collect','--run','--mode','rolling'],'timeout_seconds':600}
    raise ValueError('Unknown task')

def assess_result(task,report):
    if report.get('fatal_error'):return 'failed'
    rows=report.get('observations',[])if task=='measurements'else report.get('results',[])
    if not rows:return 'failed'
    all_rows=report.get('observations',[])+report.get('results',[])
    failures=any(r.get('status')in('error','weather_error','window_closed')for r in all_rows)
    useful=any(r.get('status')==('recent'if task=='measurements'else'issued')for r in rows)
    if not useful:return 'failed'
    return 'partial'if failures else'completed'

def execute(task,output_dir,stations=(),*,now=None,environ=None,run=subprocess.run,lock_path=None):
    now=now or dt.datetime.now(UTC);environ=dict(os.environ if environ is None else environ)
    plan=plan_run(task,now)
    if plan['task']=='smoke'and not stations:raise ValueError('Smoke requires --station; it must not launch all-station rolling inference')
    if not environ.get('PM25_UPDATE_KEY'):raise ValueError('PM25_UPDATE_KEY runner secret is required')
    output_dir=Path(output_dir);output_dir.mkdir(parents=True,exist_ok=True)
    ident=now.strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:8]
    summary_path=output_dir/(ident+'-scheduler.json');child_path=output_dir/(ident+'-updates.json');log_path=output_dir/(ident+'-updates.log')
    record={'runner':'deterministic_python','agent_used':False,'started_at_utc':now.isoformat(),
            'plan':plan,'stations':list(stations),'state':'running','update_report':child_path.name}
    lock_path=Path(lock_path)if lock_path is not None else Path(tempfile.gettempdir())/f'pm25-update-{os.getuid()}.lock'
    with lock_path.open('a')as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError('Another updater is running; skip overlapping execution')from None
        command=[sys.executable,str(ROOT/'operational/run_hosted.py'),'--non-interactive',*plan['arguments'],'--output',str(child_path)]
        for station in stations:command.extend(['--station',station])
        try:
            with log_path.open('x')as log:
                result=run(command,env=environ,stdout=log,stderr=subprocess.STDOUT,timeout=plan['timeout_seconds'],check=False)
            record['return_code']=result.returncode
            child=json.loads(child_path.read_text())if child_path.is_file()else{}
            record['state']=assess_result(plan['task'],child)if result.returncode==0 else'failed'
            record['jobs']=child.get('jobs',[])
            record['forecast_counts']=child.get('counts',{})
        except subprocess.TimeoutExpired:
            record['state']='timed_out'
        except Exception as exc:
            record['state']='failed';record['error_type']=type(exc).__name__
        finally:
            record['finished_at_utc']=dt.datetime.now(UTC).isoformat()
            with summary_path.open('x')as summary:json.dump(record,summary,indent=2);summary.write('\n')
    return record,summary_path

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--task',choices=['auto','measurements','preissue','smoke'],default='auto')
    p.add_argument('--output-dir',type=Path,default=ROOT/'operational/runner_logs')
    p.add_argument('--station',action='append',default=[],help='Restrict a manual smoke/diagnostic run to selected stations')
    a=p.parse_args()
    try:record,path=execute(a.task,a.output_dir,a.station)
    except(ValueError,RuntimeError)as exc:
        a.output_dir.mkdir(parents=True,exist_ok=True)
        rejection=a.output_dir/(dt.datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:8]+'-rejected.json')
        with rejection.open('x')as f:json.dump({'state':'rejected','task':a.task,'reason':str(exc),'agent_used':False},f,indent=2)
        p.exit(2,str(exc)+'\n')
    print(json.dumps({'state':record['state'],'report':str(path),'agent_used':False}))
    return 0 if record['state']=='completed'else 1

if __name__=='__main__':sys.exit(main())
