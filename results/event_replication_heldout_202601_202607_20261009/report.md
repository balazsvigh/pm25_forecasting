# Seasonal event-enrichment replication

Verified held-out subset: **11,067 usable station-days, 6,770 rises, 180 stations and 262,343 common valid hourly labels** in PL/DE/CZ during January and July 2026. All 76,375 saved test samples were checked against dataset times, station mapping, targets and masks before selecting these cases. No training, inference or downloads. Sixty-seven prepared days absent from the original usable-events table were excluded.

TCN hourly MAE is lower than persistence in all six cases. Crossed station/three-day-block intervals for paired station-day MAE support improvement in four; CZ/January and DE/January intervals include zero. Among shared-majority rises at 50 km, clear paired improvement appears only in PL/January and CZ/July; regional coherence alone does not establish forecastability.

**July ≥25 µg/m³ recall is only 3.14% in CZ (15/477 true hours), 0% in DE (0/220), and 0.8% in PL (1/125).** Persistence recalls more of these rare hours but raises more false alarms. Low summer global MAE conceals this detection failure. This is an enrichment subset, not a replacement for full-test performance.

| case | country | month | prepared_days | enriched_days | missing_source_days | rises | stations | matched_rises |
|---|---|---|---|---|---|---|---|---|
| PL_202601 | PL | 2026-01 | 1547 | 1541 | 6 | 1077 | 50 | 443 |
| PL_202607 | PL | 2026-07 | 1545 | 1537 | 8 | 779 | 50 | 681 |
| DE_202601 | DE | 2026-01 | 3100 | 3089 | 11 | 2036 | 100 | 1273 |
| DE_202607 | DE | 2026-07 | 3098 | 3067 | 31 | 1416 | 100 | 1248 |
| CZ_202601 | CZ | 2026-01 | 926 | 923 | 3 | 746 | 30 | 162 |
| CZ_202607 | CZ | 2026-07 | 918 | 910 | 8 | 716 | 30 | 257 |

## Spatial support at 50 km

| case | status | count | all_rises | mean | ci_low | ci_high |
|---|---|---|---|---|---|---|
| CZ_202601 | unknown_insufficient_neighbors | 198 | 746 | 0.265 | 0.106 | 0.425 |
| CZ_202601 | shared_majority | 447 | 746 | 0.599 | 0.442 | 0.746 |
| CZ_202601 | no_neighbor_rise | 28 | 746 | 0.038 | 0.016 | 0.066 |
| CZ_202601 | partial_support | 73 | 746 | 0.098 | 0.047 | 0.157 |
| CZ_202607 | unknown_insufficient_neighbors | 193 | 716 | 0.27 | 0.141 | 0.436 |
| CZ_202607 | shared_majority | 340 | 716 | 0.475 | 0.34 | 0.596 |
| CZ_202607 | no_neighbor_rise | 58 | 716 | 0.081 | 0.046 | 0.127 |
| CZ_202607 | partial_support | 125 | 716 | 0.175 | 0.1 | 0.26 |
| DE_202601 | unknown_insufficient_neighbors | 462 | 2036 | 0.227 | 0.146 | 0.324 |
| DE_202601 | shared_majority | 1251 | 2036 | 0.614 | 0.526 | 0.696 |
| DE_202601 | no_neighbor_rise | 86 | 2036 | 0.042 | 0.024 | 0.066 |
| DE_202601 | partial_support | 237 | 2036 | 0.116 | 0.079 | 0.163 |
| DE_202607 | unknown_insufficient_neighbors | 337 | 1416 | 0.238 | 0.147 | 0.335 |
| DE_202607 | shared_majority | 674 | 1416 | 0.476 | 0.366 | 0.567 |
| DE_202607 | no_neighbor_rise | 148 | 1416 | 0.105 | 0.069 | 0.161 |
| DE_202607 | partial_support | 257 | 1416 | 0.181 | 0.115 | 0.269 |
| PL_202601 | unknown_insufficient_neighbors | 627 | 1077 | 0.582 | 0.447 | 0.723 |
| PL_202601 | shared_majority | 353 | 1077 | 0.328 | 0.216 | 0.442 |
| PL_202601 | no_neighbor_rise | 46 | 1077 | 0.043 | 0.018 | 0.077 |
| PL_202601 | partial_support | 51 | 1077 | 0.047 | 0.021 | 0.076 |
| PL_202607 | unknown_insufficient_neighbors | 447 | 779 | 0.574 | 0.421 | 0.724 |
| PL_202607 | shared_majority | 236 | 779 | 0.303 | 0.191 | 0.407 |
| PL_202607 | no_neighbor_rise | 55 | 779 | 0.071 | 0.031 | 0.123 |
| PL_202607 | partial_support | 41 | 779 | 0.053 | 0.022 | 0.088 |

## Matched event-minus-control changes

| case | feature | n | mean | median | ci_low | ci_high |
|---|---|---|---|---|---|---|
| CZ_202601 | pm10 | 162 | 31.29 | 28.9 | 21.332 | 44.855 |
| CZ_202601 | no2 | 89 | 4.967 | 5.1 | -6.557 | 16.476 |
| CZ_202601 | o3 | 38 | -6.705 | -6.85 | -38.903 | 20.052 |
| CZ_202601 | relative_humidity_2m | 162 | 2.833 | 2.0 | -1.696 | 9.113 |
| CZ_202601 | temperature_2m | 162 | 0.42 | 0.3 | -0.647 | 1.463 |
| CZ_202607 | pm10 | 252 | 8.542 | 6.6 | -0.084 | 18.572 |
| CZ_202607 | no2 | 155 | 3.131 | 0.9 | -1.689 | 9.443 |
| CZ_202607 | o3 | 88 | -0.152 | 2.2 | -16.808 | 12.954 |
| CZ_202607 | relative_humidity_2m | 257 | -0.14 | 1.0 | -7.347 | 5.538 |
| CZ_202607 | temperature_2m | 257 | 0.575 | 0.5 | -0.244 | 1.666 |
| DE_202601 | pm10 | 1193 | 19.956 | 15.652 | 14.892 | 29.777 |
| DE_202601 | no2 | 1197 | 6.136 | 4.602 | 1.965 | 9.963 |
| DE_202601 | o3 | 0 | nan | nan | nan | nan |
| DE_202601 | relative_humidity_2m | 1273 | 0.693 | 1.0 | -1.216 | 2.535 |
| DE_202601 | temperature_2m | 1273 | -0.486 | -0.3 | -1.556 | 0.369 |
| DE_202607 | pm10 | 1138 | 16.955 | 10.453 | 12.731 | 24.166 |
| DE_202607 | no2 | 1196 | 4.515 | 3.17 | 1.489 | 7.609 |
| DE_202607 | o3 | 0 | nan | nan | nan | nan |
| DE_202607 | relative_humidity_2m | 1248 | -1.131 | 0.0 | -4.744 | 2.272 |
| DE_202607 | temperature_2m | 1248 | 0.529 | 0.3 | -0.132 | 1.32 |
| PL_202601 | pm10 | 388 | 38.329 | 28.25 | 29.419 | 55.519 |
| PL_202601 | no2 | 293 | 10.011 | 7.8 | 5.742 | 15.867 |
| PL_202601 | o3 | 189 | -16.174 | -14.2 | -21.976 | -9.478 |
| PL_202601 | relative_humidity_2m | 443 | 3.919 | 3.0 | 1.606 | 6.229 |
| PL_202601 | temperature_2m | 443 | 0.199 | 0.4 | -1.041 | 1.563 |
| PL_202607 | pm10 | 590 | 12.044 | 9.65 | 9.119 | 15.034 |
| PL_202607 | no2 | 475 | 8.246 | 5.0 | 3.672 | 13.211 |
| PL_202607 | o3 | 298 | -7.837 | -6.35 | -15.499 | 0.582 |
| PL_202607 | relative_humidity_2m | 681 | 1.592 | 2.0 | -1.684 | 4.804 |
| PL_202607 | temperature_2m | 681 | 0.496 | 0.4 | -0.235 | 1.219 |

## Summer-minus-winter matched-change contrasts

| country | feature | winter_n | summer_n | summer_minus_winter | ci_low | ci_high |
|---|---|---|---|---|---|---|
| PL | pm10 | 388 | 590 | -26.285 | -47.241 | -16.658 |
| PL | no2 | 293 | 475 | -1.765 | -9.315 | 4.19 |
| PL | o3 | 189 | 298 | 8.336 | -0.295 | 17.397 |
| PL | relative_humidity_2m | 443 | 681 | -2.327 | -6.683 | 1.874 |
| PL | temperature_2m | 443 | 681 | 0.297 | -1.201 | 1.729 |
| DE | pm10 | 1193 | 1138 | -3.001 | -11.462 | 5.413 |
| DE | no2 | 1197 | 1196 | -1.622 | -6.529 | 3.729 |
| DE | o3 | 0 | 0 | nan | nan | nan |
| DE | relative_humidity_2m | 1273 | 1248 | -1.823 | -5.642 | 2.373 |
| DE | temperature_2m | 1273 | 1248 | 1.015 | -0.111 | 2.162 |
| CZ | pm10 | 162 | 252 | -22.748 | -40.516 | -7.931 |
| CZ | no2 | 89 | 155 | -1.836 | -13.317 | 12.262 |
| CZ | o3 | 38 | 88 | 6.553 | -22.076 | 39.638 |
| CZ | relative_humidity_2m | 162 | 257 | -2.973 | -11.075 | 4.272 |
| CZ | temperature_2m | 162 | 257 | 0.155 | -1.304 | 1.754 |

## Interpretation limits

All causes remain unknown. ERA5 is retrospective reanalysis; pollutant and spatial changes are associations. Spatial categories use at least two usable same-country neighbors, each with at least 12 paired observed future hours and do not identify plume trajectories. Unknown neighborhoods are a separate category; spatial fractions here use all rises as denominator.

Intervals use crossed resampling of stations and three-day UTC blocks; matched pairs additionally share weights with reused control dates. These approximate conditional intervals do not eliminate selection/confounding, account for training-seed variation, or fully represent long pollution episodes. Available-case means differ from pilot medians and have feature-specific missingness. Intervals are omitted when fewer than five stations or five time blocks have valid data, or too few bootstrap draws are usable. Sensitivity to 25/50/100 km is in spatial_summary.csv. January versus July is a two-month contrast, not an annual seasonal estimate; Seasonal contrast intervals use shared station weights across months and independently sampled month-specific time blocks. Matched controls are held fixed during resampling; matching is not rerun.

**All model errors use exactly aligned saved held-out test predictions. No checkpoint inference was performed.** Persistence uses the last originally observed finite PM2.5 at or before 08 UTC. Global/hourly scores are weighted by valid hours; bootstrap comparisons average station-day MAE differences and use common labels. Negative paired MAE differences favor TCN. Rise/spatial categories use future observations and do not establish operational forecastability. No training/downloads. Model errors by rise severity and spatial group are in model_error_summary.csv; model_error_by_severity_and_space.csv jointly stratifies both; interpretation must consider severity/composition differences. Existing pilot and model artifacts were preserved.


## Held-out all-case comparison (including non-rises)

| case | model | station_days | valid_hours | hourly_mae | hourly_rmse | hourly_bias |
|---|---|---|---|---|---|---|
| CZ_202601 | tcn | 923 | 21795 | 11.449 | 18.143 | -5.693 |
| CZ_202601 | persistence | 923 | 21795 | 13.472 | 20.045 | -2.267 |
| CZ_202607 | tcn | 910 | 20456 | 3.494 | 5.258 | -0.381 |
| CZ_202607 | persistence | 910 | 20456 | 5.508 | 8.439 | 1.569 |
| DE_202601 | tcn | 3089 | 73752 | 5.276 | 8.219 | -2.599 |
| DE_202601 | persistence | 3089 | 73752 | 6.109 | 9.332 | -0.273 |
| DE_202607 | tcn | 3067 | 72973 | 2.01 | 3.033 | -0.39 |
| DE_202607 | persistence | 3067 | 72973 | 2.443 | 3.628 | 0.539 |
| PL_202601 | tcn | 1541 | 36779 | 11.544 | 19.99 | -6.351 |
| PL_202601 | persistence | 1541 | 36779 | 13.943 | 23.94 | -2.406 |
| PL_202607 | tcn | 1537 | 36588 | 2.147 | 3.076 | 0.109 |
| PL_202607 | persistence | 1537 | 36588 | 2.803 | 3.998 | 0.582 |

## Paired station-day MAE differences (TCN minus persistence)

| case | n | mean | ci_low | ci_high |
|---|---|---|---|---|
| CZ_202601 | 923 | -2.018 | -4.12 | 0.453 |
| CZ_202607 | 910 | -2.001 | -2.852 | -1.31 |
| DE_202601 | 3089 | -0.833 | -1.82 | 0.411 |
| DE_202607 | 3067 | -0.433 | -0.622 | -0.202 |
| PL_202601 | 1541 | -2.393 | -3.642 | -1.338 |
| PL_202607 | 1537 | -0.66 | -0.968 | -0.384 |

Joint severity/spatial comparisons are in tcn_vs_persistence.csv and paired_model_comparisons.csv. Hourly threshold precision, recall and false alarms for all selected cases are in all_case_threshold_metrics.csv. This enrichment subset excludes station-days absent from the original usable-events table; coverage.csv reports exclusions.


Summary figures: [Spatial support](comparison_plots/spatial_support.png), [Matched pollutant changes](comparison_plots/matched_pollutant_changes.png).


## Elevated-hour detection at 25 µg/m³

| case | model | tp | fp | fn | precision | recall | false_alarm_rate |
|---|---|---|---|---|---|---|---|
| CZ_202601 | tcn | 7575 | 1734 | 3428 | 0.8137 | 0.6884 | 0.1607 |
| CZ_202601 | persistence | 7359 | 2493 | 3644 | 0.747 | 0.6688 | 0.231 |
| CZ_202607 | tcn | 15 | 13 | 462 | 0.5357 | 0.0314 | 0.0007 |
| CZ_202607 | persistence | 118 | 804 | 359 | 0.128 | 0.2474 | 0.0402 |
| DE_202601 | tcn | 9915 | 1769 | 8148 | 0.8486 | 0.5489 | 0.0318 |
| DE_202601 | persistence | 12839 | 4571 | 5224 | 0.7374 | 0.7108 | 0.0821 |
| DE_202607 | tcn | 0 | 0 | 220 | nan | 0.0 | 0.0 |
| DE_202607 | persistence | 34 | 398 | 186 | 0.0787 | 0.1545 | 0.0055 |
| PL_202601 | tcn | 16367 | 2014 | 4256 | 0.8904 | 0.7936 | 0.1247 |
| PL_202601 | persistence | 16230 | 2875 | 4393 | 0.8495 | 0.787 | 0.178 |
| PL_202607 | tcn | 1 | 0 | 124 | 1.0 | 0.008 | 0.0 |
| PL_202607 | persistence | 19 | 124 | 106 | 0.1329 | 0.152 | 0.0034 |

Hourly point estimates on identical common labels; no threshold-metric confidence intervals. Recall and false alarms must be considered together.

Held-out figures: [All-case MAE](heldout_plots/all_case_mae.png), [Paired spatial comparison](heldout_plots/paired_spatial_mae.png).

Execution: 7:22 elapsed, peak RSS 586,824 KiB (~573 MiB). Eight unittest tests passed; coverage, masks, error sums, threshold counts, spatial denominators and interval ordering checked. Both held-out figures visually inspected. Persistence is available for every selected day; 95 baselines are stale by one or two hours, recorded explicitly.
