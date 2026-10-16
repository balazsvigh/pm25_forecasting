# Paired validation prediction changes

**Examined all103,769 validation station-days and2,454,686 valid hourly targets, with original-mask verification of issue baselines.** No training or confirmation/test evaluation. Frozen protocol and failed screening gates remain unchanged.

The weighted arm rescues **23,399 high hours**, loses **6,077 previously detected highs**, adds **29,946 false-alarm hours**, and removes **5,577 old false alarms**. Net changes are **+17,322 detected highs** and **+24,369 false alarms**. These are dependent hourly targets, not independent episodes or alerts.

**The gains are not merely persistence on already-high days.** Of rescued hours,14,127 (**60.4%**) follow a below25 issue baseline;9,246 follow an already-high baseline and26 have an unknown baseline. However, detecting a later high hour does not establish timely onset prediction. On15,668 station-days with a fresh issue reading and complete observations through the first crossing, first-crossing recall rises **9.22%→17.05%**. In summer the corresponding increase is only **2.05%→2.92%** across1,509 days.

**The false-alarm cost is broader than slow decline after high issue pollution.** Only10,385 (**34.7%**) of new false alarms have an already-high issue baseline;19,534 have a below25 baseline and27 are unknown. Median target concentration is **17.85**, versus median weighted prediction **26.93**; **64.5%** of new false alarms occur below20. Thus these are not mostly tiny errors around25.

Within the24-hour horizon, **35.8%** of new false alarms follow the last observed high hour, **26.9%** occur in dips between observed high hours, **13.8%** precede the first observed high, and **23.5%** occur on days with no observed high target. The same composition holds in the fresh-issue/fully-observed-horizon sensitivity cohort. This is consistent with overly broad/high forecast trajectories around pollution periods, alongside genuine rescued rises. It does not prove a learned persistence mechanism, identify causes or treat separated crossings as one physical episode.

Winter accounts for **60.4% of new false alarms**. Winter false-alarm rate increases **3.76pp**, compared with the pooled increase1.10pp. Country effects differ: Germany's≥25 recall decreases1.19pp while its false-alarm rate increases0.052pp; other countries gain recall with increased false alarms. These are descriptive single-seed comparisons, not country-specific causal findings.

Approximate crossed station/three-day-block95% intervals give recall gain **+7.25pp[+5.56,+9.11]** and false-alarm increase **+1.10pp[+0.82,+1.41]**. The direction of both changes is consistent in this resampling; the1pp budget lies within the latter interval. The protocol uses point estimates, so this uncertainty does not override the failed gate. Intervals do not include training-seed variability.

**Conclusion:** weighting buys better detection and lower high-hour error, but also expands high forecasts into wrong target hours; reliable onset timing, especially in summer, remains unresolved. Do not automatically increase weights, choose a new checkpoint, relax screening gates or evaluate test. A useful next development-only question is whether discrimination improves at matched false-alarm rates or forecasts mainly shift upward; such a diagnostic must remain separate from the frozen failed screen.

| transition | hours | station_days | stations | true_median | baseline_pred_median | weighted_pred_median | issue_median | issue_known | already_high_hours | below_issue_hours | true_20_to25_hours | later_observed_high_hours |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| lost_high | 6077 | 2104 | 285 | 31.8 | 26.602 | 23.495 | 26.986 | 6075 | 3634 | 2441 | 0 | 0 |
| new_false_alarm | 29946 | 8013 | 293 | 17.845 | 22.183 | 26.931 | 21.573 | 29919 | 10385 | 19534 | 10644 | 4142 |
| removed_false_alarm | 5577 | 2049 | 280 | 18.8 | 26.239 | 23.198 | 24.568 | 5576 | 2685 | 2891 | 2328 | 647 |
| rescued_high | 23399 | 7094 | 295 | 32.141 | 22.812 | 27.402 | 22.4 | 23373 | 9246 | 14127 | 0 | 0 |

## Threshold25 transition counts

| transition | hours | station_days | true_mean | baseline_mae | weighted_mae |
|---|---|---|---|---|---|
| both_correct_high | 131765 | 12226 | 44.365 | 11.323 | 10.861 |
| both_correct_low | 2140294 | 99426 | 8.778 | 2.599 | 2.675 |
| both_false_alarm | 39791 | 7872 | 18.449 | 12.583 | 14.043 |
| both_missed_high | 77837 | 18810 | 32.501 | 15.507 | 14.666 |
| lost_high | 6077 | 2104 | 34.864 | 8.11 | 11.946 |
| new_false_alarm | 29946 | 8013 | 17.144 | 5.473 | 10.512 |
| removed_false_alarm | 5577 | 2049 | 17.856 | 8.896 | 5.379 |
| rescued_high | 23399 | 7094 | 35.836 | 13.614 | 8.684 |

## Approximate paired uncertainty

| group | metric | denominator | estimate | ci_low | ci_high | valid_replicates | support_stations | support_blocks |
|---|---|---|---|---|---|---|---|---|
| all | recall_difference | 239078 | 0.07245 | 0.05565 | 0.09108 | 500 | 298 | 118 |
| all | false_alarm_rate_difference | 2215608 | 0.011 | 0.00819 | 0.01408 | 500 | 298 | 118 |
| all | new_false_alarm_already_high_share | 29946 | 0.34679 | 0.30046 | 0.39831 | 500 | 293 | 106 |
| all | rescued_high_below_issue_share | 23399 | 0.60374 | 0.53089 | 0.66905 | 500 | 295 | 100 |
| winter | recall_difference | 145457 | 0.06625 | 0.04629 | 0.08976 | 500 | 297 | 27 |
| winter | false_alarm_rate_difference | 397423 | 0.03756 | 0.03037 | 0.04542 | 500 | 298 | 27 |
| winter | new_false_alarm_already_high_share | 18082 | 0.34144 | 0.27724 | 0.41015 | 500 | 290 | 27 |
| winter | rescued_high_below_issue_share | 13244 | 0.61265 | 0.52732 | 0.69401 | 500 | 289 | 27 |
| spring | recall_difference | 52152 | 0.05586 | 0.02815 | 0.08189 | 500 | 295 | 32 |
| spring | false_alarm_rate_difference | 591331 | 0.00556 | 0.0027 | 0.01011 | 500 | 297 | 32 |
| spring | new_false_alarm_already_high_share | 4795 | 0.46778 | 0.38275 | 0.53971 | 500 | 218 | 28 |
| spring | rescued_high_below_issue_share | 4752 | 0.44108 | 0.34624 | 0.56496 | 500 | 235 | 25 |
| summer | recall_difference | 5811 | 0.03511 | 0.01319 | 0.06867 | 500 | 243 | 31 |
| summer | false_alarm_rate_difference | 640013 | 0.00022 | 6e-05 | 0.00042 | 500 | 297 | 31 |
| summer | new_false_alarm_already_high_share | 218 | 0.42202 | 0.16612 | 0.70142 | 500 | 46 | 25 |
| summer | rescued_high_below_issue_share | 259 | 0.49035 | 0.20242 | 0.79599 | 500 | 38 | 24 |
| autumn | recall_difference | 35658 | 0.12813 | 0.10281 | 0.15455 | 500 | 277 | 31 |
| autumn | false_alarm_rate_difference | 586841 | 0.01025 | 0.00599 | 0.01453 | 500 | 298 | 31 |
| autumn | new_false_alarm_already_high_share | 6851 | 0.27383 | 0.22055 | 0.33221 | 500 | 209 | 28 |
| autumn | rescued_high_below_issue_share | 5144 | 0.73678 | 0.62659 | 0.81555 | 500 | 196 | 26 |

## First observed high hour on post-issue days

| season | cohort | station_days | baseline_recall_at_first_observed_high | baseline_predicted_crossings | baseline_median_timing_error_h | weighted_recall_at_first_observed_high | weighted_predicted_crossings | weighted_median_timing_error_h |
|---|---|---|---|---|---|---|---|---|
| all | all_observed_first_crossings | 16813 | 0.0896 | 4429 | 2.0 | 0.1673 | 6180 | 1.0 |
| all | complete_prefix_and_current_issue | 15668 | 0.0922 | 4265 | 2.0 | 0.1705 | 5915 | 1.0 |
| winter | all_observed_first_crossings | 6422 | 0.1361 | 2558 | 2.0 | 0.2364 | 3428 | 1.0 |
| winter | complete_prefix_and_current_issue | 6154 | 0.1371 | 2481 | 2.0 | 0.2369 | 3307 | 1.0 |
| spring | all_observed_first_crossings | 4274 | 0.0664 | 741 | 1.0 | 0.1144 | 1024 | 0.0 |
| spring | complete_prefix_and_current_issue | 3967 | 0.0691 | 711 | 1.0 | 0.1182 | 978 | 0.0 |
| summer | all_observed_first_crossings | 1731 | 0.0179 | 82 | 1.0 | 0.026 | 90 | 0.0 |
| summer | complete_prefix_and_current_issue | 1509 | 0.0205 | 80 | 1.0 | 0.0292 | 88 | 0.0 |
| autumn | all_observed_first_crossings | 4386 | 0.0723 | 1048 | 1.0 | 0.1735 | 1638 | 1.0 |
| autumn | complete_prefix_and_current_issue | 4038 | 0.0733 | 993 | 1.0 | 0.1736 | 1542 | 1.0 |

Countries, seasons, country×season, all24 lead hours, issue status/age, true concentration and change from issue are in transition_summary.csv. Full primary changed hours retain sample/station/time identity. A station-day can contain multiple transition classes. Unknown issue values remain unknown. Stale baselines are explicitly recorded. Forecasts are all issued at08UTC: an earlier predicted crossing is a timing forecast, not a forecast issued earlier. Missing intervening observations make first crossings uncertain; the complete-prefix/current-issue cohort is separate. Hourly false alarms before a later observed high remain false alarms under the frozen hourly criterion.

Single-seed validation associations and approximate crossed station/three-day block intervals do not establish causes or generalization. No weight/threshold/checkpoint search, fitting, training, downloads or test inference. Frozen failed gates remain unchanged. Existing outputs preserved.

[Illustrative changed station-days](examples.png) are chosen near the75th percentile of changed-hour counts in each category, not independent atmospheric episodes.


## New false-alarm timing and observation-completeness sensitivity

| cohort | timing_category | hours | fraction |
|---|---|---|---|
| all | after_last_high | 10713 | 0.3577 |
| all | before_first_high | 4142 | 0.1383 |
| all | between_observed_highs | 8050 | 0.2688 |
| all | no_observed_high | 7041 | 0.2351 |
| fresh_issue_and_full_horizon | after_last_high | 9910 | 0.3594 |
| fresh_issue_and_full_horizon | before_first_high | 3803 | 0.1379 |
| fresh_issue_and_full_horizon | between_observed_highs | 7432 | 0.2695 |
| fresh_issue_and_full_horizon | no_observed_high | 6431 | 0.2332 |

## Country net changes at threshold25

| group | net_rescued_hours | net_new_false_alarm_hours | recall_difference | false_alarm_rate_difference |
|---|---|---|---|---|
| AT | 777 | 2353 | 0.07759 | 0.01035 |
| CZ | 3821 | 5603 | 0.10434 | 0.02761 |
| DE | -439 | 419 | -0.01188 | 0.00052 |
| HR | 463 | 673 | 0.08066 | 0.01012 |
| PL | 5624 | 6199 | 0.08694 | 0.01754 |
| RO | 2881 | 3104 | 0.07835 | 0.01465 |
| SI | 1443 | 1719 | 0.09164 | 0.01266 |
| SK | 2752 | 4299 | 0.08459 | 0.0202 |

Main run1:40, peak RSS416,368KiB (~407MiB), plus a short timing postprocessing pass. Four unit tests passed. All transition/count/denominator/alignment/preservation checks passed; illustrative plots visually inspected.
