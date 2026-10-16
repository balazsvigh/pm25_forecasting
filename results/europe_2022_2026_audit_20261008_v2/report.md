# Expanded PM2.5 dataset audit

Exact none/static prediction alignment passed. Existing runs were read only. No training or downloads.

## Split coverage

| group | samples | stations | first_issue | last_issue | target_valid_fraction |
|---|---|---|---|---|---|
| train | 309768 | 297 | 2022-01-01 08:00:00+00:00 | 2025-04-07 08:00:00+00:00 | 0.9599284787324708 |
| val | 75051 | 298 | 2025-04-08 08:00:00+00:00 | 2025-12-18 08:00:00+00:00 | 0.9840652800540077 |
| test | 76375 | 298 | 2025-12-19 08:00:00+00:00 | 2026-09-01 08:00:00+00:00 | 0.986721767594108 |

## Concentrations

| group | valid_labels | mean | q0.5 | q0.95 | q0.99 | maximum | ge25_fraction | ge50_fraction |
|---|---|---|---|---|---|---|---|---|
| train | 7136523 | 12.7224 | 9.2802 | 34.5 | 59.6 | 1017.98 | 0.1065 | 0.0177 |
| val | 1772522 | 9.3985 | 7.4472 | 22.609 | 38.3 | 434.416 | 0.0381 | 0.004 |
| test | 1808661 | 12.7681 | 8.9 | 36.2 | 63.8 | 969.0 | 0.1118 | 0.0208 |

## Aligned comparison

| model | n | mae | rmse | median_ae | bias |
|---|---|---|---|---|---|
| none | 1808096 | 4.0162 | 7.5911 | 2.101 | -1.0177 |
| static | 1808096 | 3.9782 | 7.5194 | 2.1279 | -0.8546 |
| persistence | 1808096 | 5.4385 | 9.72 | 2.9843 | 0.5495 |

1,808,661 valid test labels; 1,808,096 shared comparison labels. Persistence unavailable for 34 station-days, stale for 1002; maximum observation age 47 hours. Unseen test stations: ['HR0045A'].

## Feature missingness

| group | feature | original_missing_fraction | nonfinite_fraction |
|---|---|---|---|
| train | pm2_5 | 0.0423 | 0.0338 |
| train | pm10 | 0.1259 | 0.12 |
| train | no2 | 0.2479 | 0.2263 |
| train | o3 | 0.5579 | 0.5447 |
| train | temperature_2m_fc | 0.0193 | 0.0193 |
| train | relative_humidity_2m_fc | 0.5947 | 0.5947 |
| train | pressure_msl_fc | 0.5947 | 0.5947 |
| train | precipitation_fc | 0.5947 | 0.5947 |
| train | wind_u_10m_fc | 0.5947 | 0.5947 |
| train | wind_v_10m_fc | 0.5947 | 0.5947 |
| val | pm2_5 | 0.0183 | 0.0095 |
| val | pm10 | 0.0585 | 0.0545 |
| val | no2 | 0.2739 | 0.25 |
| val | o3 | 0.7639 | 0.7562 |
| test | pm2_5 | 0.0143 | 0.0069 |
| test | pm10 | 0.0569 | 0.053 |
| test | no2 | 0.25 | 0.2311 |
| test | o3 | 0.7981 | 0.791 |

## High pollution at 25 µg/m³

| model | category | hourly_labels | true_high_hours | precision | recall | high_mae |
|---|---|---|---|---|---|---|
| none | all | 1808096 | 202226 | 0.7709 | 0.5708 | 13.3787 |
| static | all | 1808096 | 202226 | 0.7754 | 0.5771 | 13.1841 |
| persistence | all | 1808096 | 202226 | 0.5917 | 0.6113 | 14.332 |
| none | pre_existing_high | 208907 | 123617 | 0.8163 | 0.755 | 12.7633 |
| static | pre_existing_high | 208907 | 123617 | 0.8201 | 0.763 | 12.7517 |
| persistence | pre_existing_high | 208907 | 123617 | 0.5917 | 1.0 | 11.9625 |
| none | post_issue_crossing | 1599189 | 78609 | 0.6241 | 0.2811 | 14.3464 |
| static | post_issue_crossing | 1599189 | 78609 | 0.6304 | 0.2848 | 13.8641 |
| persistence | post_issue_crossing | 1599189 | 78609 | nan | 0.0 | 18.0582 |

## Interpretation and next checks

Test concentration tails are heavier than validation; this is a plausible contributor to the error gap, not proof of causation. Forecast feature coverage also changes across splits; inspect country/month missingness tables and acquisition column mappings before changing the model. Validate extreme observations against raw QC and neighboring stations. Check publication delays: the final target hour of each preceding split coincides with the next split issue time. Shared histories alone do not establish leakage.

Persistence uses original observations, not interpolated values. Threshold comparisons are hourly and retrospectively conditioned, not distinct episodes or causal labels. This audit checks processed-file consistency, not raw-source validity or weather issuance availability. CSV files provide country/month/year detail. Full provenance and definitions are in audit.json and report.txt.

## Verified execution notes

Runtime: 37.18 seconds. Peak RSS: 809,260 KiB (~790 MiB); see `resource_usage.txt`.
The six result tables match the initial run exactly after memory refinement.
Four synthetic tests passed.

The monthly tables show forecast RH, pressure, precipitation and both wind
components entirely missing in 2022–2023, partially missing in January 2024,
and complete from February 2024 onward. The cause remains unverified.
This discontinuity is the first acquisition/processing issue to investigate.
