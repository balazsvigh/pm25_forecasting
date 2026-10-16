# Matched forecast-weather comparison

```text
           model dimension group       n      mae     rmse  median_ae      bias
temperature_only       all   all 1808096 4.412042 8.510532   2.304112 -1.115686
            full       all   all 1808096 4.135783 7.890084   2.132873 -1.454960
     persistence       all   all 1808096 5.438450 9.719987   2.984326  0.549482
```

{
  "common_labels": 1808096,
  "test_samples": 76375,
  "missing_persistence_samples": 34,
  "stale_persistence_samples": 1002,
  "paired_mae_full_minus_temperature_only": -0.27625914279121555,
  "date_cluster_bootstrap_ci95": [
    -0.32986686262236276,
    -0.22910352193848954
  ],
  "bootstrap_replicates": 1000,
  "caveat": "Date-cluster interval does not capture training-seed variability or long multi-day dependence. Single-seed comparison.",
  "smoke_only": false,
  "provenance": [
    {
      "path": "/home/balazs/pm25_forecasting/datasets_experiments/weather_complete_20261008/processed/cohort_manifest.json",
      "bytes": 2363,
      "mtime_ns": 1791488619405410194,
      "sha256": "fa501535bd98859e52dc6f8444f35d12cd3a1def240d7b2efc23cf717f59ef2b"
    },
    {
      "path": "/home/balazs/pm25_forecasting/compare_pm25_weather_inputs.py",
      "bytes": 7132,
      "mtime_ns": 1791488593867389230,
      "sha256": "227342dd4b0b99a27e955fb8eafd03e8d24fdd24543134aaaa1fefe7379a5c83"
    },
    {
      "path": "/home/balazs/pm25_forecasting/results/weather_comparison_20261008/full/test_predictions.npz",
      "bytes": 11551765,
      "mtime_ns": 1791495463261755815
    },
    {
      "path": "/home/balazs/pm25_forecasting/results/weather_comparison_20261008/temperature_only/test_predictions.npz",
      "bytes": 11545961,
      "mtime_ns": 1791493361500971062
    }
  ]
}

Persistence uses the last original finite observation, including 08 UTC when observed. All scores use common target labels. Threshold categories are retrospective hourly crossings, not distinct episodes. Both variants retain identical historical weather and AQ, static context, six forecast channels, splits, hyperparameters and seed; temperature-only disables five future forecast values and masks. Full-weather cohort eligibility is a retrospective availability condition, not all-case deployment coverage.
