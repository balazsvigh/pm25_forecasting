#!/usr/bin/env python3
"""Bounded private Site updater: observations, forecasts, indexing and evaluation.

Credentials stay in hidden stdin/process memory. No model training or GPU.
"""
import argparse, concurrent.futures, datetime as dt, getpass, json, os, sys, time
import urllib.request, urllib.error, urllib.parse
UTC=dt.timezone.utc

def forecast_window_open(mode,now=None):
    now=now or dt.datetime.now(UTC)
    if now.tzinfo is None:raise ValueError('UTC-aware time required')
    now=now.astimezone(UTC)
    return mode=='rolling' or(mode=='daily' and now.hour==8 and now.minute<45)or(mode=='preissue' and now.hour==7 and now.minute<55)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base-url',default='https://pm25-atlas-live.vigh2003.chatgpt.site')
    p.add_argument('--mode',choices=['daily','rolling','preissue'],default='daily')
    p.add_argument('--station',action='append',default=[])
    p.add_argument('--maintenance',action='store_true',help='Collect hourly; additionally evaluate latest runs at 10/16 UTC')
    p.add_argument('--run',action='store_true',help='Issue forecasts using fresh delivered weather')
    p.add_argument('--collect',action='store_true',help='Refresh independent PM2.5 records for every configured station')
    p.add_argument('--evaluate',action='store_true',help='Evaluate saved forecasts against subsequently reported targets')
    p.add_argument('--latest-evaluation',action='store_true',help='Evaluate latest rolling/daily/preissue runs, including explicit partial windows')
    p.add_argument('--recent-evaluation',action='store_true',help='Evaluate indexed issues from the last four days, including older completed windows')
    p.add_argument('--cohort',help='Evaluate an exact published forecast cohort')
    p.add_argument('--index-forecasts',action='store_true',help='Index existing forecasts for map playback; no inference')
    p.add_argument('--output',help='Create a new JSON summary; never overwrite')
    p.add_argument('--non-interactive',action='store_true',help='Require PM25_UPDATE_KEY in the environment; never prompt')
    a=p.parse_args()
    if a.output and os.path.lexists(a.output):p.error('Output already exists; choose a fresh report path')
    if a.output and not os.path.isdir(os.path.dirname(os.path.abspath(a.output))):p.error('Output parent directory must exist before updates start')
    if a.maintenance:
        a.collect=True
        if dt.datetime.now(UTC).hour in (10,16):a.evaluate=True;a.recent_evaluation=True
    base=a.base_url.rstrip('/');parsed=urllib.parse.urlsplit(base)
    if parsed.scheme!='https' or parsed.hostname not in ('pm25-atlas-live.vigh2003.chatgpt.site','pm25-atlas-live.almondslug8.chatgpt.site') or parsed.path not in ('','/') or parsed.port is not None or parsed.username or parsed.query or parsed.fragment:p.error('Only the configured private Site origin is allowed')
    token=os.environ.get('PM25_SITE_SERVICE_TOKEN')
    update_key=os.environ.get('PM25_UPDATE_KEY')
    if not update_key and not a.non_interactive and sys.stdin.isatty():
        update_key=getpass.getpass('Authorized updater key (hidden): ')
    if not update_key:p.error('Set PM25_UPDATE_KEY for authorized unattended updates; no agent or Site service token is required')
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    opener=urllib.request.build_opener(NoRedirect)
    def request(path,method='GET',payload=None):
        if not path.startswith('/api/'):raise ValueError('Same-site API paths only')
        for attempt in range(2):
            try:
                req=urllib.request.Request(base+path,method=method,data=json.dumps(payload).encode() if payload is not None else None,headers={**({'OAI-Sites-Authorization':'Bearer '+token}if token else{}),'User-Agent':'PM25-Atlas-Research/1.0','X-PM25-Update-Key':update_key,**({'Content-Type':'application/json'} if payload is not None else {})})
                with opener.open(req,timeout=90) as res:
                    body=res.read(2*1024*1024+1)
                    if len(body)>2*1024*1024:raise ValueError('Response limit exceeded')
                    return json.loads(body)
            except urllib.error.HTTPError as exc:
                if attempt or exc.code not in (429,502,503,504):raise RuntimeError('Site HTTP '+str(exc.code)) from None
                time.sleep(2)
            except (OSError,ValueError) as exc:
                if attempt:raise RuntimeError(type(exc).__name__+' contacting Site') from None
                time.sleep(2)
    health=request('/api/health')
    if health.get('storage') is not True:raise RuntimeError('Durable storage is not ready')
    catalog=request('/api/stations')['stations'];by_id={s['station_id']:s for s in catalog}
    if set(a.station)-by_id.keys():p.error('Unknown station')
    coverage=[];available=set()
    for country in sorted({s['country'] for s in catalog}):
        data=request('/api/coverage?'+urllib.parse.urlencode({'country':country}));ids={s['station_id']for s in data['stations']if s['feed_discovered']};available.update(ids)
        coverage.append({'country':country,'configured':len(data['stations']),'feed_discovered':len(ids)})
    selected=a.station or sorted(available);all_selected=a.station or sorted(by_id)
    output={'started_at_utc':dt.datetime.now(UTC).isoformat(),'model_version':health['model_version'],'mode':a.mode,'coverage':coverage,'observations':[],'results':[],'evaluations':[],'indexed':[],'jobs':[]}
    def job_start(kind,total):return request('/api/jobs?kind='+kind,'POST',{'action':'start','counts':{'total':total,'attempted':0}})
    def progress(kind,job,counts,finish=False,error=None):
        return request('/api/jobs?kind='+kind,'POST',{'action':'finish' if finish else 'heartbeat','job_id':job['job_id'],'counts':counts,**({'state':'failed','error':error}if error else {})})
    def run_pool(kind,ids,work):
        job=job_start(kind,len(ids));counts={'total':len(ids),'attempted':0};results=[];last=time.monotonic()
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                futures={pool.submit(work,sid):sid for sid in ids}
                for future in concurrent.futures.as_completed(futures):
                    sid=futures[future]
                    try:item=future.result()
                    except Exception as exc:item={'station_id':sid,'status':'error','error':str(exc)[:180]}
                    results.append(item);counts['attempted']+=1;status=item.get('status','evaluated');counts[status]=counts.get(status,0)+1
                    if counts['attempted']%10==0 or time.monotonic()-last>45:
                        progress(kind,job,counts);last=time.monotonic();print(f'{kind}: {counts["attempted"]}/{len(ids)}',flush=True)
            output['jobs'].append(progress(kind,job,counts,True));return sorted(results,key=lambda r:r['station_id'])
        except Exception as exc:
            output['jobs'].append(progress(kind,job,counts,True,str(exc)[:180]));raise
    try:
        if a.collect:
            def collect(sid):
                data=request('/api/observations?'+urllib.parse.urlencode({'station':sid}),'POST',{})
                record=request('/api/observations?'+urllib.parse.urlencode({'station':sid}))
                if not record or record.get('checked_at_utc')!=data.get('checked_at_utc'):raise RuntimeError('Observation metadata readback failed')
                return {'station_id':sid,'status':data['status'],'measurement_end_utc':data.get('latest',{}).get('end_utc')if data.get('latest')else None,'checked_at_utc':data['checked_at_utc'],'readback_verified':True}
            output['observations']=run_pool('observations',all_selected,collect)
        weather_errors={}
        if a.run:
            now=dt.datetime.now(UTC)
            allowed=forecast_window_open(a.mode,now)
            if not allowed:raise RuntimeError('Forecast window closed; no forecast inputs were collected')
            kind='preissue' if a.mode=='preissue'else'forecasts';job=job_start(kind,len(selected));counts={'total':len(selected),'attempted':0,'weather_uploaded':0}
            try:
                variables='temperature_2m,relative_humidity_2m,pressure_msl,precipitation,wind_speed_10m,wind_direction_10m'
                for start in range(0,len(selected),10):
                    if not forecast_window_open(a.mode):break
                    batch=selected[start:start+10];params={'latitude':','.join(str(by_id[s]['latitude'])for s in batch),'longitude':','.join(str(by_id[s]['longitude'])for s in batch),'hourly':variables,'past_days':3,'forecast_days':2,'timezone':'UTC','wind_speed_unit':'kmh'}
                    try:
                        # No Site credentials are ever sent to the weather provider.
                        with opener.open(urllib.request.Request('https://api.open-meteo.com/v1/forecast?'+urllib.parse.urlencode(params),headers={'User-Agent':'PM25-Prospective-Research/1.0'}),timeout=60)as response:
                            raw=response.read(2*1024*1024+1)
                            if len(raw)>2*1024*1024:raise ValueError('Weather batch too large')
                            payload=json.loads(raw)
                        fetched=dt.datetime.now(UTC).isoformat();records=payload if isinstance(payload,list)else[payload]
                        if len(records)!=len(batch):raise ValueError('Weather location count mismatch')
                        def upload(pair):
                            sid,record=pair;request('/api/weather?'+urllib.parse.urlencode({'station':sid}),'POST',{'payload':record,'fetched_at_utc':fetched});return sid
                        with concurrent.futures.ThreadPoolExecutor(max_workers=3)as pool:
                            futures={pool.submit(upload,pair):pair[0]for pair in zip(batch,records)}
                            for f in concurrent.futures.as_completed(futures):
                                try:f.result();counts['weather_uploaded']+=1
                                except Exception as exc:weather_errors[futures[f]]=type(exc).__name__+' uploading weather'
                    except Exception as exc:
                        for sid in batch:weather_errors[sid]=type(exc).__name__+' fetching weather'
                    progress(kind,job,counts);time.sleep(1)
                def forecast(sid):
                    if not forecast_window_open(a.mode):return {'station_id':sid,'status':'window_closed','error':'Forecast capture window closed; no issue was requested'}
                    if sid in weather_errors:return {'station_id':sid,'status':'weather_error','error':weather_errors[sid]}
                    data=request('/api/forecast?'+urllib.parse.urlencode({'station':sid,'mode':a.mode}),'POST');key=data.get('run_key')
                    if not key:raise RuntimeError('No immutable run key')
                    saved=request('/api/run?'+urllib.parse.urlencode({'station':sid,'key':key}))
                    if saved.get('forecast',{}).get('run_key')!=key or not saved.get('input_snapshot'):raise RuntimeError('Immutable readback failed')
                    return {'station_id':sid,'status':data['status'],'reused':data.get('reused',False),'readback_verified':True,'readiness':data.get('readiness'),'run_key':key,'cohort':data['mode']+'~'+data['nominal_reference_time_utc']}
                with concurrent.futures.ThreadPoolExecutor(max_workers=3)as pool:
                    futures={pool.submit(forecast,sid):sid for sid in selected}
                    for f in concurrent.futures.as_completed(futures):
                        try:item=f.result()
                        except Exception as exc:item={'station_id':futures[f],'status':'error','error':str(exc)[:180]}
                        output['results'].append(item);counts['attempted']+=1;status=item['status'];counts[status]=counts.get(status,0)+1
                        if counts['attempted']%10==0:progress(kind,job,counts);print(f'forecasts: {counts["attempted"]}/{len(selected)}',flush=True)
                output['jobs'].append(progress(kind,job,counts,True))
            except Exception as exc:output['jobs'].append(progress(kind,job,counts,True,str(exc)[:180]));raise
        if a.index_forecasts or a.run:
            groups={}
            if a.run:
                for item in output['results']:
                    if item.get('cohort'):groups[item['cohort']]=groups.get(item['cohort'],0)+1
            for sid in (all_selected if a.index_forecasts else []):
                try:
                    row=request('/api/forecast-map','POST',{'station_id':sid});output['indexed'].append({'station_id':sid,'status':row.get('status')})
                    if row.get('reference_time_utc'):groups[row['mode']+'~'+row['reference_time_utc']]=groups.get(row['mode']+'~'+row['reference_time_utc'],0)+1
                except Exception as exc:output['indexed'].append({'station_id':sid,'status':'error','error':str(exc)[:180]})
            for cohort,count in groups.items():request('/api/forecast-map','POST',{'cohort':cohort,'expected_stations':count})
        if a.evaluate:
            recent={}
            if a.recent_evaluation:
                cutoff=dt.datetime.now(UTC)-dt.timedelta(days=4)
                cohorts=[c for c in request('/api/forecast-catalog')['cohorts'] if dt.datetime.fromisoformat(c['reference_time_utc'].replace('Z','+00:00'))>=cutoff]
                if len(cohorts)>16:raise RuntimeError('More than16 recent issues; select explicit cohorts for a bounded evaluation')
                for c in cohorts:
                    grid=request('/api/forecast-map?'+urllib.parse.urlencode({'cohort':c['cohort_id']}))
                    if grid.get('truncated'):raise RuntimeError('Forecast matrix truncated; refuse incomplete evaluation selection')
                    for row in grid['rows']:
                        if row['status']=='issued' and (not a.station or row['station_id'] in a.station):recent.setdefault(row['station_id'],[]).append(c['cohort_id'])
            def evaluate(sid):
                if a.recent_evaluation:
                    records=[]
                    for cohort in recent[sid]:
                        try:
                            data=request('/api/evaluate?'+urllib.parse.urlencode({'station':sid,'cohort':cohort}),'POST')
                            records.append({'cohort':cohort,'status':data.get('status','evaluated'),'observed_target_hours':data.get('observed_target_hours'),'model':data.get('model'),'persistence':data.get('persistence')})
                        except Exception as exc:records.append({'cohort':cohort,'status':'error','error':str(exc)[:180]})
                    return {'station_id':sid,'status':'error'if any(r['status']=='error'for r in records)else'evaluated','issues':records}
                params={'station':sid,**({'cohort':a.cohort}if a.cohort else{'latest':'1'}if a.latest_evaluation else{'days':2})}
                data=request('/api/evaluate?'+urllib.parse.urlencode(params),'POST')
                return {'station_id':sid,'status':data.get('status','evaluated'),'observed_target_hours':data.get('observed_target_hours'),'model':data.get('model'),'persistence':data.get('persistence')}
            output['evaluations']=run_pool('evaluation',sorted(recent)if a.recent_evaluation else selected,evaluate)
    except Exception as exc:
        output['fatal_error']=str(exc)[:180]
        raise
    finally:
        output['checked_at_utc']=dt.datetime.now(UTC).isoformat();output['counts']={s:sum(r['status']==s for r in output['results'])for s in sorted({r['status']for r in output['results']})}
        if a.output:
            with open(a.output,'x')as f:json.dump(output,f,indent=2)
        print(json.dumps(output,indent=2))
if __name__=='__main__':main()
