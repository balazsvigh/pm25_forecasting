"""Scheduler boundaries, failure reporting and noninteractive updater behavior."""
import datetime as dt
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import urllib.error
from unittest.mock import patch

from operational.run_hosted import forecast_window_open,main as update_main
from operational.scheduled_update import assess_result,execute,plan_run

UTC=dt.timezone.utc
NOW=dt.datetime(2026,12,4,7,15,tzinfo=UTC)

class ScheduledUpdateTests(unittest.TestCase):
    def test_strict_window_and_timezone_conversion(self):
        self.assertTrue(forecast_window_open('preissue',NOW))
        self.assertFalse(forecast_window_open('preissue',NOW.replace(minute=55)))
        for hour in (6,8,11):
            with self.assertRaises(ValueError):plan_run('preissue',NOW.replace(hour=hour))
        local=dt.datetime(2026,12,4,8,15,tzinfo=dt.timezone(dt.timedelta(hours=1)))
        self.assertEqual(plan_run('preissue',local)['reference_time_utc'],'2026-12-04T08:00:00+00:00')
        with self.assertRaises(ValueError):plan_run('preissue',NOW.replace(tzinfo=None))

    def test_late_auto_never_quietly_falls_back_to_collection(self):
        self.assertEqual(plan_run('auto',NOW)['task'],'preissue')
        self.assertEqual(plan_run('auto',NOW.replace(hour=8))['task'],'measurements')
        with self.assertRaises(ValueError):plan_run('auto',NOW.replace(minute=56))

    def test_failure_and_missingness_have_different_meanings(self):
        self.assertEqual(assess_result('measurements',{'observations':[{'status':'recent'},{'status':'unavailable'}]}),'completed')
        self.assertEqual(assess_result('preissue',{'results':[{'status':'issued'},{'status':'withheld'}]}),'completed')
        self.assertEqual(assess_result('preissue',{'results':[{'status':'issued'},{'status':'window_closed'}]}),'partial')
        self.assertEqual(assess_result('preissue',{'results':[{'status':'withheld'}]}),'failed')
        self.assertEqual(assess_result('measurements',{'observations':[{'status':'stale'}]}),'failed')
        self.assertEqual(assess_result('preissue',{'fatal_error':'failed','results':[{'status':'issued'}]}),'failed')

    def test_timer_executes_ordinary_script_and_preserves_unique_reports(self):
        with tempfile.TemporaryDirectory()as tmp:
            calls=[]
            def child(command,**options):
                calls.append(command)
                self.assertIn('--non-interactive',command)
                self.assertNotIn('private-test-value',command)
                path=Path(command[command.index('--output')+1])
                path.write_text(json.dumps({'observations':[{'status':'recent'}],'jobs':[],'counts':{}}))
                return subprocess.CompletedProcess(command,0)
            env={'PM25_UPDATE_KEY':'private-test-value'}
            first,p1=execute('measurements',tmp,now=NOW,environ=env,run=child,lock_path=Path(tmp)/'lock')
            second,p2=execute('measurements',tmp,now=NOW,environ=env,run=child,lock_path=Path(tmp)/'lock')
            self.assertEqual(first['state'],'completed');self.assertFalse(first['agent_used'])
            self.assertNotEqual(p1,p2);self.assertEqual(len(calls),2)
            self.assertNotIn('private-test-value',p1.read_text())

    def test_timeout_and_child_failures_leave_machine_readable_evidence(self):
        for failure,expected in [(subprocess.TimeoutExpired('runner',1),'timed_out'),(OSError('provider failed'),'failed')]:
            with tempfile.TemporaryDirectory()as tmp:
                def child(*args,**kwargs):raise failure
                report,path=execute('measurements',tmp,now=NOW,environ={'PM25_UPDATE_KEY':'test'},run=child,lock_path=Path(tmp)/'lock')
                self.assertEqual(report['state'],expected);self.assertTrue(path.is_file())

    def test_missing_secret_or_unbounded_smoke_never_starts_an_update(self):
        with tempfile.TemporaryDirectory()as tmp:
            def child(*args,**kwargs):self.fail('Unexpected update')
            with self.assertRaises(ValueError):execute('measurements',tmp,now=NOW,environ={},run=child)
            with self.assertRaises(ValueError):execute('smoke',tmp,now=NOW,environ={'PM25_UPDATE_KEY':'test'},run=child)

    def test_cli_fails_instead_of_prompting_in_automation(self):
        environment={k:v for k,v in os.environ.items()if k not in('PM25_UPDATE_KEY','PM25_SITE_SERVICE_TOKEN')}
        result=subprocess.run(['python3','operational/run_hosted.py','--collect','--non-interactive'],env=environment,input='',text=True,capture_output=True,timeout=5)
        self.assertNotEqual(result.returncode,0);self.assertIn('PM25_UPDATE_KEY',result.stderr)

    def test_overlapping_timer_is_refused_before_any_second_update(self):
        with tempfile.TemporaryDirectory()as tmp:
            def child(command,**options):
                with self.assertRaises(RuntimeError):execute('measurements',tmp,now=NOW,environ={'PM25_UPDATE_KEY':'test'},run=lambda *a,**k:self.fail('Overlap'),lock_path=Path(tmp)/'lock')
                return subprocess.CompletedProcess(command,1)
            execute('measurements',tmp,now=NOW,environ={'PM25_UPDATE_KEY':'test'},run=child,lock_path=Path(tmp)/'lock')

    def test_updater_keeps_failure_report_and_needs_no_authoring_token(self):
        class Response:
            def __init__(self,data):self.data=data
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,limit):return json.dumps(self.data).encode()
        class Opener:
            def open(inner,request,timeout):
                self.assertIsNone(request.get_header('Oai-sites-authorization'))
                self.assertEqual(request.get_header('X-pm25-update-key'),'test')
                path=request.full_url
                if path.endswith('/api/health'):return Response({'storage':True,'model_version':'unit'})
                if path.endswith('/api/stations'):return Response({'stations':[{'station_id':'UNIT','country':'DE'}]})
                if '/api/coverage?'in path:return Response({'stations':[{'station_id':'UNIT','feed_discovered':True}]})
                raise urllib.error.HTTPError(path,400,'rejected',{},None)
        with tempfile.TemporaryDirectory()as tmp:
            path=Path(tmp)/'failure.json'
            with patch.dict(os.environ,{'PM25_UPDATE_KEY':'test'},clear=True),patch('sys.argv',['run_hosted.py','--collect','--non-interactive','--output',str(path)]),patch('urllib.request.build_opener',return_value=Opener()),contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(RuntimeError):update_main()
            self.assertEqual(json.loads(path.read_text())['fatal_error'],'Site HTTP 400')

    def test_existing_reports_are_rejected_before_network_or_writes(self):
        with tempfile.TemporaryDirectory()as tmp:
            path=Path(tmp)/'keep.json';path.write_text('keep original')
            with patch('sys.argv',['run_hosted.py','--collect','--output',str(path)]),patch('urllib.request.build_opener',side_effect=AssertionError('Network started')),contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):update_main()
            self.assertEqual(path.read_text(),'keep original')

if __name__=='__main__':unittest.main()
