# Seasonal event-enrichment replication

| case | country | month | prepared_days | enriched_days | missing_source_days | rises | stations | matched_rises |
|---|---|---|---|---|---|---|---|---|
| PL_202501 | PL | 2025-01 | 1550 | 1550 | 0 | 1166 | 50 | 634 |
| PL_202507 | PL | 2025-07 | 1544 | 1538 | 6 | 859 | 50 | 705 |
| DE_202501 | DE | 2025-01 | 3100 | 3097 | 3 | 1926 | 100 | 1549 |
| DE_202507 | DE | 2025-07 | 3100 | 3100 | 0 | 1051 | 100 | 983 |
| CZ_202501 | CZ | 2025-01 | 930 | 916 | 14 | 795 | 30 | 214 |
| CZ_202507 | CZ | 2025-07 | 930 | 923 | 7 | 757 | 30 | 237 |

## Spatial support at 50 km

| case | status | count | all_rises | mean | ci_low | ci_high |
|---|---|---|---|---|---|---|
| CZ_202501 | unknown_insufficient_neighbors | 228 | 795 | 0.287 | 0.115 | 0.46 |
| CZ_202501 | shared_majority | 470 | 795 | 0.591 | 0.448 | 0.714 |
| CZ_202501 | no_neighbor_rise | 27 | 795 | 0.034 | 0.013 | 0.06 |
| CZ_202501 | partial_support | 70 | 795 | 0.088 | 0.049 | 0.141 |
| CZ_202507 | unknown_insufficient_neighbors | 196 | 757 | 0.259 | 0.114 | 0.411 |
| CZ_202507 | shared_majority | 397 | 757 | 0.524 | 0.396 | 0.666 |
| CZ_202507 | no_neighbor_rise | 51 | 757 | 0.067 | 0.034 | 0.111 |
| CZ_202507 | partial_support | 113 | 757 | 0.149 | 0.082 | 0.233 |
| DE_202501 | unknown_insufficient_neighbors | 467 | 1926 | 0.242 | 0.156 | 0.33 |
| DE_202501 | shared_majority | 1105 | 1926 | 0.574 | 0.49 | 0.66 |
| DE_202501 | no_neighbor_rise | 119 | 1926 | 0.062 | 0.042 | 0.087 |
| DE_202501 | partial_support | 235 | 1926 | 0.122 | 0.084 | 0.172 |
| DE_202507 | unknown_insufficient_neighbors | 283 | 1051 | 0.269 | 0.159 | 0.368 |
| DE_202507 | shared_majority | 448 | 1051 | 0.426 | 0.323 | 0.524 |
| DE_202507 | no_neighbor_rise | 153 | 1051 | 0.146 | 0.096 | 0.205 |
| DE_202507 | partial_support | 167 | 1051 | 0.159 | 0.116 | 0.205 |
| PL_202501 | unknown_insufficient_neighbors | 665 | 1166 | 0.57 | 0.431 | 0.689 |
| PL_202501 | shared_majority | 420 | 1166 | 0.36 | 0.239 | 0.48 |
| PL_202501 | no_neighbor_rise | 40 | 1166 | 0.034 | 0.015 | 0.06 |
| PL_202501 | partial_support | 41 | 1166 | 0.035 | 0.012 | 0.073 |
| PL_202507 | unknown_insufficient_neighbors | 504 | 859 | 0.587 | 0.437 | 0.715 |
| PL_202507 | shared_majority | 232 | 859 | 0.27 | 0.171 | 0.378 |
| PL_202507 | no_neighbor_rise | 50 | 859 | 0.058 | 0.029 | 0.101 |
| PL_202507 | partial_support | 73 | 859 | 0.085 | 0.046 | 0.133 |

## Matched event-minus-control changes

| case | feature | n | mean | median | ci_low | ci_high |
|---|---|---|---|---|---|---|
| CZ_202501 | pm10 | 209 | 19.199 | 16.7 | 13.322 | 26.76 |
| CZ_202501 | no2 | 120 | 7.722 | 6.7 | -1.63 | 20.784 |
| CZ_202501 | o3 | 42 | -9.986 | -7.2 | -33.327 | 6.055 |
| CZ_202501 | relative_humidity_2m | 214 | 3.785 | 2.0 | -0.059 | 8.177 |
| CZ_202501 | temperature_2m | 214 | -0.577 | -0.3 | -1.829 | 0.553 |
| CZ_202507 | pm10 | 234 | 12.276 | 8.95 | 5.581 | 21.695 |
| CZ_202507 | no2 | 154 | 5.34 | 3.0 | 0.396 | 12.554 |
| CZ_202507 | o3 | 66 | 2.058 | -0.35 | -13.465 | 18.31 |
| CZ_202507 | relative_humidity_2m | 237 | -3.806 | -2.0 | -9.216 | -0.068 |
| CZ_202507 | temperature_2m | 237 | 0.886 | 0.6 | -0.052 | 1.876 |
| DE_202501 | pm10 | 1420 | 13.883 | 11.097 | 11.525 | 16.799 |
| DE_202501 | no2 | 1387 | 12.751 | 10.676 | 6.821 | 18.63 |
| DE_202501 | o3 | 0 | nan | nan | nan | nan |
| DE_202501 | relative_humidity_2m | 1549 | 3.345 | 3.0 | 0.995 | 6.351 |
| DE_202501 | temperature_2m | 1549 | -0.736 | -0.6 | -1.736 | 0.001 |
| DE_202507 | pm10 | 880 | 12.419 | 8.976 | 9.434 | 16.511 |
| DE_202507 | no2 | 836 | 4.068 | 2.611 | 1.211 | 7.134 |
| DE_202507 | o3 | 0 | nan | nan | nan | nan |
| DE_202507 | relative_humidity_2m | 983 | -1.411 | -1.0 | -4.376 | 1.139 |
| DE_202507 | temperature_2m | 983 | 0.184 | 0.1 | -0.542 | 0.962 |
| PL_202501 | pm10 | 561 | 25.496 | 19.0 | 18.216 | 34.002 |
| PL_202501 | no2 | 448 | 10.681 | 8.2 | 4.704 | 17.498 |
| PL_202501 | o3 | 307 | -17.664 | -16.4 | -24.819 | -9.518 |
| PL_202501 | relative_humidity_2m | 634 | 2.629 | 2.0 | 0.059 | 5.281 |
| PL_202501 | temperature_2m | 634 | -0.233 | -0.05 | -1.146 | 0.561 |
| PL_202507 | pm10 | 623 | 12.298 | 10.6 | 10.231 | 15.267 |
| PL_202507 | no2 | 501 | 7.829 | 5.3 | 3.632 | 14.023 |
| PL_202507 | o3 | 311 | -13.832 | -13.1 | -21.217 | -6.268 |
| PL_202507 | relative_humidity_2m | 705 | 1.372 | 0.0 | -1.458 | 4.762 |
| PL_202507 | temperature_2m | 705 | 0.051 | 0.1 | -0.661 | 0.632 |

## Summer-minus-winter matched-change contrasts

| country | feature | winter_n | summer_n | summer_minus_winter | ci_low | ci_high |
|---|---|---|---|---|---|---|
| PL | pm10 | 561 | 623 | -13.198 | -21.699 | -6.238 |
| PL | no2 | 448 | 501 | -2.853 | -11.319 | 4.813 |
| PL | o3 | 307 | 311 | 3.832 | -5.745 | 14.891 |
| PL | relative_humidity_2m | 634 | 705 | -1.258 | -5.549 | 3.045 |
| PL | temperature_2m | 634 | 705 | 0.284 | -0.726 | 1.355 |
| DE | pm10 | 1420 | 880 | -1.464 | -6.051 | 2.716 |
| DE | no2 | 1387 | 836 | -8.683 | -15.929 | -1.415 |
| DE | o3 | 0 | 0 | nan | nan | nan |
| DE | relative_humidity_2m | 1549 | 983 | -4.756 | -8.981 | -0.883 |
| DE | temperature_2m | 1549 | 983 | 0.92 | -0.1 | 2.171 |
| CZ | pm10 | 209 | 234 | -6.922 | -17.109 | 4.12 |
| CZ | no2 | 120 | 154 | -2.382 | -14.073 | 7.276 |
| CZ | o3 | 42 | 66 | 12.043 | -12.071 | 40.842 |
| CZ | relative_humidity_2m | 214 | 237 | -7.591 | -15.358 | -1.516 |
| CZ | temperature_2m | 214 | 237 | 1.463 | 0.05 | 3.063 |

## Interpretation limits

All causes remain unknown. ERA5 is retrospective reanalysis; pollutant and spatial changes are associations. Spatial categories use at least two usable same-country neighbors, each with at least 12 paired observed future hours and do not identify plume trajectories. Unknown neighborhoods are a separate category; spatial fractions here use all rises as denominator.

Intervals use crossed resampling of stations and three-day UTC blocks; matched pairs additionally share weights with reused control dates. These approximate conditional intervals do not eliminate selection/confounding, account for training-seed variation, or fully represent long pollution episodes. Available-case means differ from pilot medians and have feature-specific missingness. Intervals are omitted when fewer than five stations or five time blocks have valid data, or too few bootstrap draws are usable. Sensitivity to 25/50/100 km is in spatial_summary.csv. January versus July is a two-month contrast, not an annual seasonal estimate; Seasonal contrast intervals use shared station weights across months and independently sampled month-specific time blocks. Matched controls are held fixed during resampling; matching is not rerun.

**TCN errors are training diagnostics for January 2025 and validation diagnostics for July 2025. They are not independent test performance.** The original checkpoint, training scalers and unchanged architecture were used for inference only. No training/downloads. Model errors by rise severity and spatial group are in model_error_summary.csv; model_error_by_severity_and_space.csv jointly stratifies both; interpretation must consider severity/composition differences. Existing pilot and model artifacts were preserved.


Summary figures: [Spatial support](comparison_plots/spatial_support.png), [Matched pollutant changes](comparison_plots/matched_pollutant_changes.png).

## Main findings and verification

The six cases contain **11,124 source-usable station-days, 6,554 rises and
4,322 matched controls**, across 180 distinct stations. All six matched PM10
mean-change intervals exclude zero on the positive side. NO2/O3/RH signatures
vary; Germany has no available O3 pairs. This replicates a particulate
co-rise association, not a common emissions cause.

At 50 km, shared-majority support covers 27–59% of all rises across cases;
24–59% have insufficient well-observed neighbors. Only 3–15% have no rising
neighbor among at least two well-observed neighbors. These proportions are
sensitive to radius and station sampling; missing neighborhoods cannot be
classified as isolated sources.

Poland's matched PM10 change is lower in July than January by 13.20 µg/m³
(95% interval -21.70 to -6.24). Germany and Czechia's PM10 month contrasts
have intervals spanning zero. Germany's NO2 contrast is -8.68 µg/m³
(-15.93 to -1.41). These selected two-month contrasts should not be generalized
to all seasons or attributed to a particular source.

Five replication/uncertainty unit tests passed. Output checks verified
6,554 unique rise rows, 4,322 control matches, all spatial denominators and
exclusive categories, unknown attributions, model train/validation labels,
and interval ordering. The refined checkpoint predictions reproduce the
first inference output exactly. Both summary figures were visually inspected.

Original six-case execution: 7:03.19, peak RSS 556,076 KiB (~543 MiB).
Refined summary/inference execution reusing case outputs: 1:14.09,
peak RSS 543,968 KiB (~531 MiB). Both output sets and the original pilot are
preserved. No training/downloads. See `EVENT_REPLICATION.md` for reproduction.
