import unittest
import tempfile,json
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pandas as pd
from diagnose_pm25_precursors import trend,neighbor_stats,forecast_features,match_controls,fixed_rule_scores,common_warning_scores,WEATHER,RADII,LAGS

class PrecursorTests(unittest.TestCase):
    def test_observation_delay_excludes_newer_values(self):
        values=np.arange(25,dtype=float)
        expected=trend(values,3)
        values[-3:]=999999
        self.assertEqual(trend(values,3),expected)
        self.assertEqual(expected[0],6)
        values[13:16]=np.nan
        self.assertTrue(np.isnan(trend(values,3)[0]))

    def test_neighbor_early_baseline_and_unknown(self):
        # 3/10 is above25%, 3/13 below: use early baseline, not recent.
        n,mean,fraction=neighbor_stats(np.array([3.,3.]),np.array([13.,13.]))
        self.assertEqual((n,mean,fraction),(2,3,1))
        n,mean,fraction=neighbor_stats(np.array([3.,np.nan]),np.array([13.,13.]))
        self.assertEqual(n,1);self.assertTrue(np.isnan(fraction))

    def test_forecast_fixed_windows_and_missingness(self):
        f=pd.DataFrame({n+'_fc':np.arange(24,dtype=float) for n in WEATHER})
        a=forecast_features(f);self.assertEqual(a['forecast_temperature_2m_delta'],18)
        f.loc[8,'precipitation_fc']=np.nan
        self.assertTrue(np.isnan(forecast_features(f)['forecast_precipitation_total']))
        f.loc[:2,'temperature_2m_fc']=np.nan
        self.assertTrue(np.isnan(forecast_features(f)['forecast_temperature_2m_delta']))

    def test_controls_same_station_baseline_only_replacement(self):
        d=pd.DataFrame(dict(dataset_row=[1,2,3,4],station_id=['A','A','A','B'],
            decision_time_utc=pd.to_datetime(['2025-01-03','2025-01-02','2025-01-01','2025-01-01'],utc=True),
            is_rise_event=[True,True,False,False],local_pm2_5_baseline_lag1=[10.,11.,10.5,10.],rise_bin=['3-5','3-5','no_rise','no_rise']))
        p=match_controls(d);self.assertEqual(list(p.control_row),[3,3])
        d['future_peak']=1e9;d['era5_rh']=np.nan
        pd.testing.assert_frame_equal(p,match_controls(d))
        d.loc[2,'local_pm2_5_baseline_lag1']=100
        self.assertTrue(match_controls(d).empty)

    def test_unknown_rule_denominators(self):
        d=pd.DataFrame(dict(is_rise_event=[True,False,True],rise_abs=[4.,0.,7.]))
        for radius in RADII:
            for lag in LAGS:d[f'neighbor_rising_fraction_{radius}km_lag{lag}']=[1.,1.,np.nan]
        for lag in LAGS:
            d[f'local_pm2_5_delta_lag{lag}']=[3.,0.,np.nan]
            d[f'local_pm2_5_baseline_lag{lag}']=[13.,10.,np.nan]
        r=next(v for v in fixed_rule_scores(d) if v['rule']=='neighbor_majority_50km_lag1' and v['severity_min']==3)
        self.assertEqual((r['tp'],r['fp'],r['fn'],r['unknown_days']),(1,1,0,1))
        self.assertEqual(r['true_events_total'],2);self.assertEqual(r['true_events_available'],1)
        d.loc[0,'local_pm2_5_baseline_lag1']=np.nan
        common=[v for v in common_warning_scores(d) if v['severity_min']==3 and v['rule'].endswith('lag1')]
        self.assertEqual(len(common),2)
        self.assertTrue(all(v['available_days']==1 and v['excluded_days']==2 for v in common))

    def test_extraction_uses_metadata_coordinates_and_no_future_aq(self):
        from diagnose_pm25_precursors import extract_case,POLS
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);case=root/'case';case.mkdir();src=root/'PL_previous_runs'/'processed';src.mkdir(parents=True)
            time=pd.Timestamp('2025-01-02T08:00Z')
            pd.DataFrame([dict(dataset_row=1,station_id='A',decision_time_utc=time,is_rise_event=True,rise_abs=4,rise_bin='3-5',issue_pm25=10)]).to_csv(case/'enriched_station_days.csv',index=False)
            (case/'metadata.json').write_text(json.dumps(dict(country='PL',month='2025-01')))
            (src/'aq_manifest.json').write_text(json.dumps(dict(aq_clean_file=str(root/'aq'))))
            for f in [root/'aq',src/'feature_names.json',case/'trajectories.parquet']:f.touch()
            hours=pd.date_range(time-pd.Timedelta(hours=24),time+pd.Timedelta(hours=24),freq='h')
            aq={sid:pd.DataFrame({pol:np.arange(49,dtype=float) for pol in POLS},index=hours) for sid in ['A','B','C']}
            fc=pd.DataFrame(dict(dataset_row=[1]*24,lead_h=np.arange(1,25),**{n+'_fc':np.arange(24,dtype=float) for n in WEATHER}))
            stations=pd.DataFrame(dict(station_id=['A','B','C'],country=['PL']*3,lat=[50,50.01,50.02],lon=[10,10.01,10.02]))
            with patch('diagnose_pm25_precursors.raw_aq',return_value=aq),patch('diagnose_pm25_precursors.pd.read_parquet',return_value=fc):
                before,_=extract_case(case,'PL','2025-01',root,stations)
                for a in aq.values():a.loc[a.index>time,:]=999999
                after,_=extract_case(case,'PL','2025-01',root,stations)
            pd.testing.assert_frame_equal(before,after)
            self.assertEqual(before.neighbor_count_50km_lag1.iloc[0],2)

if __name__=='__main__':unittest.main()
