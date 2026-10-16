# Matched forecast-weather comparison

**SMOKE TEST ONLY: tiny models and samples; not scientific performance evidence.**

```text
           model dimension group   n       mae      rmse  median_ae       bias
temperature_only       all   all 757 13.714372 18.232825  10.398652 -13.702941
            full       all   all 757 13.709394 18.231324  10.371589 -13.698639
     persistence       all   all 757  6.923310 11.063953   4.000000   0.723180
```

{
  "common_labels": 757,
  "test_samples": 32,
  "missing_persistence_samples": 0,
  "stale_persistence_samples": 0,
  "paired_mae_full_minus_temperature_only": -0.004978236781994233,
  "date_cluster_bootstrap_ci95": [
    -0.016179080320168147,
    0.005342462344929327
  ],
  "bootstrap_replicates": 1000,
  "caveat": "Date-cluster interval does not capture training-seed variability or long multi-day dependence. Single-seed comparison.",
  "smoke_only": true,
  "provenance": [
    {
      "path": "/home/balazs/pm25_forecasting/datasets_experiments/weather_complete_20261008_smoke/processed/cohort_manifest.json",
      "bytes": 2300,
      "mtime_ns": 1791488520186172969,
      "sha256": "391f574b592c452dac1ffb7cc48f8accbcd1c049d1173ad7af0f26ca3363749f"
    },
    {
      "path": "/home/balazs/pm25_forecasting/compare_pm25_weather_inputs.py",
      "bytes": 7132,
      "mtime_ns": 1791488593867389230,
      "sha256": "227342dd4b0b99a27e955fb8eafd03e8d24fdd24543134aaaa1fefe7379a5c83"
    },
    {
      "path": "/home/balazs/pm25_forecasting/results/weather_comparison_20261008_smoke/full/test_predictions.npz",
      "bytes": 6083,
      "mtime_ns": 1791488619338147634,
      "sha256": "a549e6ebdfe6223291b39b11ea069baa1e1b770819fe4a534f5d3635f3d71ee3"
    },
    {
      "path": "/home/balazs/pm25_forecasting/results/weather_comparison_20261008_smoke/temperature_only/test_predictions.npz",
      "bytes": 6083,
      "mtime_ns": 1791488542307138849,
      "sha256": "abb50b52d96dea1668feecbd8898737e7f63b806eb067b4dfcc1905e4773a0e1"
    }
  ]
}

Persistence uses the last original finite observation, including 08 UTC when observed. All scores use common target labels. Threshold categories are retrospective hourly crossings, not distinct episodes. Both variants retain identical historical weather and AQ, static context, six forecast channels, splits, hyperparameters and seed; temperature-only disables five future forecast values and masks. Full-weather cohort eligibility is a retrospective availability condition, not all-case deployment coverage.
