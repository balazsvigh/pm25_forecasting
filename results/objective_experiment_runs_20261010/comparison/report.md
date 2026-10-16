# Development-only objective comparison

     arm dimension   group  valid_hours      mae  high_mae_25  recall_25  false_alarm_rate_25
baseline       all     all      2454686 3.806657    12.827537   0.576557             0.020477
baseline    season  winter       542880 6.231677    11.940246   0.683790             0.076744
baseline    season  spring       643483 3.811225    14.404912   0.453041             0.012604
baseline    season  summer       645824 2.246343    19.069885   0.102220             0.000555
baseline    season  autumn       622499 3.305858    13.122711   0.397078             0.012031
baseline      rise    rise      1476633 4.460558    14.091427   0.514524             0.018505
baseline      rise nonrise       975975 2.816005     8.655662   0.781462             0.023274
weighted       all     all      2454686 3.860546    11.914479   0.649010             0.031475
weighted    season  winter       542880 6.378232    11.160387   0.750036             0.114301
weighted    season  spring       643483 3.826318    13.592738   0.508897             0.018164
weighted    season  summer       645824 2.269109    18.597346   0.137326             0.000772
weighted    season  autumn       622499 3.351326    11.446956   0.525212             0.022282
weighted      rise    rise      1476633 4.478207    13.023981   0.599661             0.031177
weighted      rise nonrise       975975 2.925293     8.256733   0.811796             0.031917

```json
{
  "high25_mae_relative_gain": 0.07117959804504936,
  "pooled_recall25_absolute_gain": 0.07245334158726435,
  "global_mae_relative_cost": 0.014156542669221617,
  "false_alarm_rate25_absolute_cost": 0.010998786788998773,
  "gates": {
    "high25_mae_gain": false,
    "global_mae_cost": true,
    "false_alarm_cost": false,
    "pooled_recall_gain": true,
    "winter_recall_no_decrease": true,
    "summer_recall_no_decrease": true
  },
  "passed_all": false,
  "interpretation": "Development screening, not statistical proof or test confirmation; another paired seed required for a strong claim."
}
```

No test predictions read. Future-defined rise strata are retrospective. One paired seed is exploratory.
