#!/usr/bin/env python3
"""Run the private hosted experiment, with bounded concurrency and readback.

No training/GPU/laptop data are needed. The caller must obtain supported Site
service access afresh; tokens are read from hidden stdin or an environment value.
"""
import argparse, concurrent.futures, datetime as dt, getpass, json, os, sys, time
import urllib.request, urllib.error, urllib.parse
UTC=dt.timezone.utc

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base-url',default='https://pm25-atlas-live.almondslug8.chatgpt.site')
    p.add_argument('--mode',choices=['daily','rolling'],default='daily')
    p.add_argument('--station',action='append',default=[])
    p.add_argument('--run',action='store_true',help='Issue forecasts; otherwise only discover current feed coverage')
    p.add_argument('--evaluate',action='store_true',help='Score matured daily forecasts from two days ago')
    p.add_argument('--output',help='Create a new summary JSON (never overwrite)')
    a=p.parse_args()
    base=a.base_url.rstrip('/');parsed=urllib.parse.urlsplit(base)
    if parsed.scheme!='https' or parsed.hostname!='pm25-atlas-live.almondslug8.chatgpt.site' or parsed.path not in ('','/'):
        p.error('Only the configured private Site origin is allowed for this credential')
    token=os.environ.get('PM25_SITE_SERVICE_TOKEN') or getpass.getpass('Site service access (hidden): ')
    if not token: p.error('Supported Site service access is required')
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    opener=urllib.request.build_opener(NoRedirect)
    def request(path,method='GET',payload=None):
        if not path.startswith('/api/'):raise ValueError('Only same-site API paths are allowed')
        for attempt in range(2):
            try:
                req=urllib.request.Request(base+path,method=method,data=json.dumps(payload).encode() if payload is not None else None,headers={'OAI-Sites-Authorization':'Bearer '+token,**({'Content-Type':'application/json'} if payload is not None else {})})
                with opener.open(req,timeout=90) as res:
                    body=res.read(2*1024*1024+1)
                    if len(body)>2*1024*1024:raise ValueError('Response exceeds limit')
                    return json.loads(body)
            except urllib.error.HTTPError as exc:
                if attempt or exc.code not in (429,502,503,504):raise RuntimeError('Site HTTP '+str(exc.code)) from None
                time.sleep(2)
            except (OSError,ValueError) as exc:
                if attempt:raise RuntimeError(type(exc).__name__+' while contacting Site') from None
                time.sleep(2)
    health=request('/api/health')
    if health.get('storage') is not True:raise RuntimeError('Hosted durable storage is not ready')
    catalog=request('/api/stations')['stations'];by_id={s['station_id']:s for s in catalog}
    if set(a.station)-by_id.keys():p.error('Unknown station selection')
    coverage=[];available=set()
    for country in sorted({s['country'] for s in catalog}):
        result=request('/api/coverage?'+urllib.parse.urlencode({'country':country}))
        ids={s['station_id'] for s in result['stations'] if s['feed_discovered']};available.update(ids)
        coverage.append({'country':country,'configured':len(result['stations']),'feed_discovered':len(ids)})
    selected=[sid for sid in (a.station or sorted(available)) if sid in available]
    weather_errors={}
    current=dt.datetime.now(UTC)
    issue_window=a.mode=='rolling' or (current.hour==8 and current.minute<45)
    if a.run and issue_window:
        variables='temperature_2m,relative_humidity_2m,pressure_msl,precipitation,wind_speed_10m,wind_direction_10m'
        for start in range(0,len(selected),10):
            batch=selected[start:start+10]
            params={'latitude':','.join(str(by_id[s]['latitude']) for s in batch),'longitude':','.join(str(by_id[s]['longitude']) for s in batch),'hourly':variables,'past_days':3,'forecast_days':2,'timezone':'UTC','wind_speed_unit':'kmh'}
            # Provider requests never receive Site service credentials.
            weather_url='https://api.open-meteo.com/v1/forecast?'+urllib.parse.urlencode(params)
            try:
                with opener.open(urllib.request.Request(weather_url,headers={'User-Agent':'PM25-Research-Prospective/1.0'}),timeout=60) as response:
                    raw=response.read(2*1024*1024+1)
                    if len(raw)>2*1024*1024:raise ValueError('Weather batch exceeds limit')
                    payload=json.loads(raw)
                fetched=dt.datetime.now(UTC).isoformat();payloads=payload if isinstance(payload,list) else [payload]
                if len(payloads)!=len(batch):raise ValueError('Weather location batch count mismatch')
                for sid,record in zip(batch,payloads):
                    try:request('/api/weather?'+urllib.parse.urlencode({'station':sid}),'POST',{'payload':record,'fetched_at_utc':fetched})
                    except Exception as exc:weather_errors[sid]=type(exc).__name__+' while uploading weather'
            except Exception as exc:
                for sid in batch:weather_errors[sid]=type(exc).__name__+' while fetching/uploading weather'
            time.sleep(1)
    def run(sid):
        now=dt.datetime.now(UTC)
        if a.mode=='daily' and not (now.hour==8 and now.minute<45):
            return {'station_id':sid,'status':'outside_issue_window'}
        if sid in weather_errors:return {'station_id':sid,'status':'weather_error','error':weather_errors[sid]}
        params=urllib.parse.urlencode({'station':sid,'mode':a.mode})
        try:
            result=request('/api/forecast?'+params,'POST')
            key=result.get('run_key')
            if not key:raise RuntimeError('No immutable run identifier returned')
            readback=request('/api/run?'+urllib.parse.urlencode({'station':sid,'key':key}))
            if readback.get('forecast',{}).get('run_key')!=key or not readback.get('input_snapshot'):
                raise RuntimeError('Immutable input/forecast readback failed')
            return {'station_id':sid,'status':result['status'],'reused':result.get('reused',False),'readback_verified':True,'readiness':result.get('readiness'),'run_key':key}
        except Exception as exc:return {'station_id':sid,'status':'error','error':str(exc)[:180]}
    results=[]
    if a.run:
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            for result in pool.map(run,selected):results.append(result)
    evaluations=[]
    if a.evaluate:
        def evaluate(sid):
            try:
                data=request('/api/evaluate?'+urllib.parse.urlencode({'station':sid,'days':2}),'POST')
                return {'station_id':sid,'status':data.get('status','evaluated'),'observed_target_hours':data.get('observed_target_hours'),'model':data.get('model'),'persistence':data.get('persistence')}
            except Exception as exc:return {'station_id':sid,'status':'error','error':str(exc)[:180]}
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:evaluations=list(pool.map(evaluate,selected))
    counts={status:sum(r['status']==status for r in results) for status in sorted({r['status'] for r in results})}
    summary={'checked_at_utc':dt.datetime.now(UTC).isoformat(),'model_version':health['model_version'],'mode':a.mode,'coverage':coverage,'counts':counts,'results':results,'evaluations':evaluations}
    if a.output:
        with open(a.output,'x') as f:json.dump(summary,f,indent=2)
    print(json.dumps(summary,indent=2))
if __name__=='__main__':main()
