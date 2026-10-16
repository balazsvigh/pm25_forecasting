# Pre-issue precursor diagnostic

**Completed: 22,191 station-days, 13,324 rises and 10,795 baseline-matched event/control pairs across 180 stations in twelve cases.** January 2025 is training, July 2025 validation; January/July 2026 are test confirmation with the same fixed definitions. Those test outcomes were previously inspected, so this is temporal replication rather than an untouched test.

**No consistent early neighborhood warning emerged under the tested definitions.** Matched event-minus-control intervals for both one-hour-delayed 50km neighbor mean change and neighbor rising fraction include zero in all twelve cases. The corresponding local PM2.5 morning-change intervals also include zero throughout. This does not prove that rises are inherently unpredictable or that other precursor windows cannot help.

The fixed neighbor-majority warning detects only **4.8–18.8%** of 2026 rises on days where its signal is available, with non-rise false-alarm rates **5.0–23.0%**. Neighborhood coverage is about **41.6–42.1% PL, 67.7–72.3% CZ, 76.5–76.9% DE**. Unknown neighborhoods are excluded, not treated as quiet. On the exact common local/neighbor cohort, neighbor precision divided by rise prevalence is **0.52–1.07**, so a high-looking precision can largely reflect frequent rises rather than useful discrimination. These are station-day rise warnings, not hourly ≥25 exceedance predictions.

One isolated primary association is forecast humidity change in PL/January 2026: event-minus-control **+3.89 percentage points**, approximate unadjusted 95% interval **[+0.75,+6.83]**. It did not establish a repeated signal across training/validation/countries; avoid selecting it solely from the inspected test. No broad precursor or causal claim is supported here.

The current evidence does **not justify launching neighbor-input training on this signal definition**. Further work would need candidate windows and incremental value beyond local history specified on development data, plus actual reporting/release availability. There was no fitting, inference, training or download in this diagnostic; existing outputs were preserved.

| case | split | days | rises | stations | matched_rises | matched_fraction |
|---|---|---|---|---|---|---|
| PL_202501 | train | 1550 | 1166 | 50 | 865 | 0.741852487135506 |
| DE_202501 | train | 3097 | 1926 | 100 | 1812 | 0.940809968847352 |
| CZ_202501 | train | 916 | 795 | 30 | 340 | 0.4276729559748428 |
| PL_202507 | val | 1538 | 859 | 50 | 849 | 0.9883585564610011 |
| DE_202507 | val | 3100 | 1051 | 100 | 1050 | 0.9990485252140818 |
| CZ_202507 | val | 923 | 757 | 30 | 435 | 0.5746367239101717 |
| PL_202601 | test | 1541 | 1077 | 50 | 738 | 0.6852367688022284 |
| DE_202601 | test | 3089 | 2036 | 100 | 1804 | 0.8860510805500982 |
| CZ_202601 | test | 923 | 746 | 30 | 278 | 0.3726541554959786 |
| PL_202607 | test | 1537 | 779 | 50 | 772 | 0.9910141206675225 |
| DE_202607 | test | 3067 | 1416 | 100 | 1382 | 0.9759887005649718 |
| CZ_202607 | test | 910 | 716 | 30 | 470 | 0.6564245810055865 |

## train: fixed primary matched event-minus-control associations

| case | feature | n | mean | ci_low | ci_high |
|---|---|---|---|---|---|
| PL_202501 | local_pm2_5_delta_lag1 | 865 | 0.4414 | -2.4875 | 4.7946 |
| PL_202501 | local_pm10_delta_lag1 | 768 | 0.5462 | -2.8357 | 4.8379 |
| PL_202501 | local_no2_delta_lag1 | 631 | 0.382 | -3.8572 | 3.5622 |
| PL_202501 | local_o3_delta_lag1 | 415 | -1.0704 | -5.9618 | 6.2956 |
| PL_202501 | neighbor_mean_delta_50km_lag1 | 356 | 0.9284 | -4.2523 | 6.5318 |
| PL_202501 | neighbor_rising_fraction_50km_lag1 | 356 | 0.0082 | -0.1444 | 0.1037 |
| PL_202501 | forecast_temperature_2m_delta | 865 | -0.0587 | -1.0938 | 0.9895 |
| PL_202501 | forecast_relative_humidity_2m_delta | 865 | 2.6545 | -1.8304 | 6.0035 |
| PL_202501 | forecast_precipitation_total | 865 | -1.0812 | -2.5676 | 0.2743 |
| DE_202501 | local_pm2_5_delta_lag1 | 1812 | 0.6212 | -0.6729 | 2.1412 |
| DE_202501 | local_pm10_delta_lag1 | 1688 | 0.629 | -0.9862 | 2.4208 |
| DE_202501 | local_no2_delta_lag1 | 1619 | 0.529 | -2.0612 | 3.1169 |
| DE_202501 | local_o3_delta_lag1 | 0 | nan | nan | nan |
| DE_202501 | neighbor_mean_delta_50km_lag1 | 1388 | 0.8217 | -0.2961 | 1.9889 |
| DE_202501 | neighbor_rising_fraction_50km_lag1 | 1388 | -0.0047 | -0.0764 | 0.0622 |
| DE_202501 | forecast_temperature_2m_delta | 1812 | 0.2786 | -0.9189 | 1.3558 |
| DE_202501 | forecast_relative_humidity_2m_delta | 1812 | 1.3806 | -1.8974 | 5.6736 |
| DE_202501 | forecast_precipitation_total | 1812 | -0.5124 | -1.9279 | 1.1067 |
| CZ_202501 | local_pm2_5_delta_lag1 | 340 | 2.3437 | -3.6141 | 9.1785 |
| CZ_202501 | local_pm10_delta_lag1 | 340 | 2.4912 | -3.9013 | 9.5604 |
| CZ_202501 | local_no2_delta_lag1 | 217 | 4.982 | -2.986 | 13.0437 |
| CZ_202501 | local_o3_delta_lag1 | 88 | 1.1375 | -8.8251 | 10.1959 |
| CZ_202501 | neighbor_mean_delta_50km_lag1 | 230 | -1.2675 | -5.6926 | 3.3908 |
| CZ_202501 | neighbor_rising_fraction_50km_lag1 | 230 | 0.0176 | -0.0961 | 0.1801 |
| CZ_202501 | forecast_temperature_2m_delta | 340 | -0.367 | -2.1914 | 1.0408 |
| CZ_202501 | forecast_relative_humidity_2m_delta | 340 | 4.4368 | -2.9495 | 12.4458 |
| CZ_202501 | forecast_precipitation_total | 340 | -0.1162 | -1.6794 | 1.075 |

## val: fixed primary matched event-minus-control associations

| case | feature | n | mean | ci_low | ci_high |
|---|---|---|---|---|---|
| PL_202507 | local_pm2_5_delta_lag1 | 849 | -0.333 | -1.1506 | 0.6709 |
| PL_202507 | local_pm10_delta_lag1 | 745 | -0.4534 | -1.8245 | 1.1166 |
| PL_202507 | local_no2_delta_lag1 | 609 | -1.0913 | -4.6003 | 1.7719 |
| PL_202507 | local_o3_delta_lag1 | 373 | -2.9369 | -9.9839 | 3.946 |
| PL_202507 | neighbor_mean_delta_50km_lag1 | 351 | -0.3057 | -1.4614 | 0.9795 |
| PL_202507 | neighbor_rising_fraction_50km_lag1 | 351 | 0.0068 | -0.0886 | 0.0826 |
| PL_202507 | forecast_temperature_2m_delta | 849 | -0.0096 | -0.9291 | 0.897 |
| PL_202507 | forecast_relative_humidity_2m_delta | 849 | -0.3571 | -5.176 | 3.367 |
| PL_202507 | forecast_precipitation_total | 849 | -0.969 | -3.5309 | 1.5789 |
| DE_202507 | local_pm2_5_delta_lag1 | 1050 | -0.358 | -0.8067 | 0.0578 |
| DE_202507 | local_pm10_delta_lag1 | 948 | -0.385 | -1.5468 | 0.9216 |
| DE_202507 | local_no2_delta_lag1 | 898 | -0.6613 | -3.3086 | 2.3942 |
| DE_202507 | local_o3_delta_lag1 | 0 | nan | nan | nan |
| DE_202507 | neighbor_mean_delta_50km_lag1 | 767 | -0.1304 | -0.47 | 0.2288 |
| DE_202507 | neighbor_rising_fraction_50km_lag1 | 767 | -0.007 | -0.0509 | 0.0281 |
| DE_202507 | forecast_temperature_2m_delta | 1050 | -0.2978 | -1.8571 | 0.9019 |
| DE_202507 | forecast_relative_humidity_2m_delta | 1050 | -0.496 | -4.4718 | 4.8372 |
| DE_202507 | forecast_precipitation_total | 1050 | 0.1225 | -1.8147 | 1.4672 |
| CZ_202507 | local_pm2_5_delta_lag1 | 435 | 1.6293 | -1.2411 | 5.9172 |
| CZ_202507 | local_pm10_delta_lag1 | 429 | 2.426 | -2.4933 | 7.8942 |
| CZ_202507 | local_no2_delta_lag1 | 356 | -2.069 | -5.9415 | 2.3576 |
| CZ_202507 | local_o3_delta_lag1 | 210 | 4.4326 | -8.3803 | 14.7607 |
| CZ_202507 | neighbor_mean_delta_50km_lag1 | 294 | 1.6438 | -0.8575 | 3.9213 |
| CZ_202507 | neighbor_rising_fraction_50km_lag1 | 294 | 0.0352 | -0.1071 | 0.1657 |
| CZ_202507 | forecast_temperature_2m_delta | 435 | 0.5405 | -0.8552 | 2.1961 |
| CZ_202507 | forecast_relative_humidity_2m_delta | 435 | -2.8517 | -10.8668 | 3.5465 |
| CZ_202507 | forecast_precipitation_total | 435 | -1.7166 | -5.298 | 1.278 |

## test: fixed primary matched event-minus-control associations

| case | feature | n | mean | ci_low | ci_high |
|---|---|---|---|---|---|
| PL_202601 | local_pm2_5_delta_lag1 | 738 | -2.0329 | -7.3217 | 5.5962 |
| PL_202601 | local_pm10_delta_lag1 | 667 | -1.9127 | -7.5031 | 6.9355 |
| PL_202601 | local_no2_delta_lag1 | 546 | 1.6471 | -2.1123 | 5.8176 |
| PL_202601 | local_o3_delta_lag1 | 340 | -0.9713 | -7.3689 | 3.566 |
| PL_202601 | neighbor_mean_delta_50km_lag1 | 327 | -0.1343 | -8.1179 | 10.1865 |
| PL_202601 | neighbor_rising_fraction_50km_lag1 | 327 | 0.0271 | -0.0435 | 0.1033 |
| PL_202601 | forecast_temperature_2m_delta | 738 | -0.1699 | -1.3783 | 1.3012 |
| PL_202601 | forecast_relative_humidity_2m_delta | 738 | 3.8925 | 0.7524 | 6.8338 |
| PL_202601 | forecast_precipitation_total | 738 | -0.7617 | -2.3053 | 0.129 |
| DE_202601 | local_pm2_5_delta_lag1 | 1804 | -1.3464 | -4.3649 | 0.7712 |
| DE_202601 | local_pm10_delta_lag1 | 1692 | -1.8199 | -4.7974 | 0.9283 |
| DE_202601 | local_no2_delta_lag1 | 1717 | 0.491 | -1.4112 | 2.1197 |
| DE_202601 | local_o3_delta_lag1 | 0 | nan | nan | nan |
| DE_202601 | neighbor_mean_delta_50km_lag1 | 1404 | -0.5588 | -2.7231 | 1.6961 |
| DE_202601 | neighbor_rising_fraction_50km_lag1 | 1404 | -0.0337 | -0.1053 | 0.042 |
| DE_202601 | forecast_temperature_2m_delta | 1804 | -0.8297 | -2.0486 | 0.5374 |
| DE_202601 | forecast_relative_humidity_2m_delta | 1804 | 2.3529 | -1.4715 | 6.6673 |
| DE_202601 | forecast_precipitation_total | 1804 | -1.1338 | -2.2864 | -0.0483 |
| CZ_202601 | local_pm2_5_delta_lag1 | 278 | -0.5558 | -7.2312 | 7.2874 |
| CZ_202601 | local_pm10_delta_lag1 | 278 | 0.6935 | -7.0918 | 9.2247 |
| CZ_202601 | local_no2_delta_lag1 | 201 | 1.4142 | -3.3345 | 6.0245 |
| CZ_202601 | local_o3_delta_lag1 | 78 | 0.8071 | -9.7192 | 9.7094 |
| CZ_202601 | neighbor_mean_delta_50km_lag1 | 193 | -1.3567 | -8.0252 | 3.9306 |
| CZ_202601 | neighbor_rising_fraction_50km_lag1 | 193 | 0.0475 | -0.1369 | 0.1946 |
| CZ_202601 | forecast_temperature_2m_delta | 278 | -0.3508 | -1.5719 | 0.8244 |
| CZ_202601 | forecast_relative_humidity_2m_delta | 278 | 4.7254 | -0.1748 | 10.7941 |
| CZ_202601 | forecast_precipitation_total | 278 | -0.4302 | -1.7665 | 0.5762 |
| PL_202607 | local_pm2_5_delta_lag1 | 772 | -0.4653 | -1.1672 | 0.5344 |
| PL_202607 | local_pm10_delta_lag1 | 684 | -0.7609 | -2.0884 | 0.835 |
| PL_202607 | local_no2_delta_lag1 | 564 | 0.4324 | -2.601 | 3.5669 |
| PL_202607 | local_o3_delta_lag1 | 339 | -1.5218 | -9.3719 | 7.4976 |
| PL_202607 | neighbor_mean_delta_50km_lag1 | 329 | -0.4132 | -1.518 | 0.7002 |
| PL_202607 | neighbor_rising_fraction_50km_lag1 | 329 | -0.0642 | -0.1869 | 0.0249 |
| PL_202607 | forecast_temperature_2m_delta | 772 | -0.2102 | -1.0992 | 0.7357 |
| PL_202607 | forecast_relative_humidity_2m_delta | 772 | -0.5462 | -4.7185 | 3.5606 |
| PL_202607 | forecast_precipitation_total | 772 | -0.129 | -1.7435 | 1.676 |
| DE_202607 | local_pm2_5_delta_lag1 | 1382 | -0.2357 | -1.0852 | 0.5987 |
| DE_202607 | local_pm10_delta_lag1 | 1271 | -0.206 | -1.3646 | 1.6969 |
| DE_202607 | local_no2_delta_lag1 | 1345 | -0.1284 | -2.3513 | 1.783 |
| DE_202607 | local_o3_delta_lag1 | 0 | nan | nan | nan |
| DE_202607 | neighbor_mean_delta_50km_lag1 | 1067 | 0.2898 | -0.3999 | 1.1682 |
| DE_202607 | neighbor_rising_fraction_50km_lag1 | 1067 | 0.0138 | -0.0289 | 0.0578 |
| DE_202607 | forecast_temperature_2m_delta | 1382 | -0.7908 | -1.9043 | 0.1155 |
| DE_202607 | forecast_relative_humidity_2m_delta | 1382 | 2.1589 | -1.4158 | 5.9257 |
| DE_202607 | forecast_precipitation_total | 1382 | 0.5705 | -0.2984 | 1.8828 |
| CZ_202607 | local_pm2_5_delta_lag1 | 470 | -1.6229 | -3.9102 | 0.7111 |
| CZ_202607 | local_pm10_delta_lag1 | 465 | -1.5492 | -6.7198 | 3.2159 |
| CZ_202607 | local_no2_delta_lag1 | 371 | 0.6771 | -3.7407 | 5.1608 |
| CZ_202607 | local_o3_delta_lag1 | 163 | 3.1023 | -9.2133 | 13.5988 |
| CZ_202607 | neighbor_mean_delta_50km_lag1 | 291 | -0.2639 | -2.0309 | 1.6668 |
| CZ_202607 | neighbor_rising_fraction_50km_lag1 | 291 | -0.029 | -0.171 | 0.1149 |
| CZ_202607 | forecast_temperature_2m_delta | 470 | -0.7368 | -1.9708 | 0.4583 |
| CZ_202607 | forecast_relative_humidity_2m_delta | 470 | 4.383 | -1.0038 | 9.9463 |
| CZ_202607 | forecast_precipitation_total | 470 | 1.5387 | -0.2236 | 4.6308 |

## Fixed one-hour-delayed warnings

| case | split | rule | available_days | unknown_days | tp | fp | fn | precision | recall | false_alarm_rate |
|---|---|---|---|---|---|---|---|---|---|---|
| PL_202501 | train | neighbor_majority_50km_lag1 | 650 | 900 | 37 | 24 | 463 | 0.6066 | 0.074 | 0.16 |
| PL_202501 | train | local_pm25_rise_lag1 | 1545 | 5 | 88 | 60 | 1075 | 0.5946 | 0.0757 | 0.1571 |
| DE_202501 | train | neighbor_majority_50km_lag1 | 2374 | 723 | 62 | 72 | 1391 | 0.4627 | 0.0427 | 0.0782 |
| DE_202501 | train | local_pm25_rise_lag1 | 3073 | 24 | 104 | 109 | 1807 | 0.4883 | 0.0544 | 0.0938 |
| CZ_202501 | train | neighbor_majority_50km_lag1 | 656 | 260 | 76 | 13 | 490 | 0.8539 | 0.1343 | 0.1444 |
| CZ_202501 | train | local_pm25_rise_lag1 | 893 | 23 | 107 | 28 | 666 | 0.7926 | 0.1384 | 0.2333 |
| PL_202507 | val | neighbor_majority_50km_lag1 | 647 | 891 | 43 | 58 | 313 | 0.4257 | 0.1208 | 0.1993 |
| PL_202507 | val | local_pm25_rise_lag1 | 1535 | 3 | 104 | 160 | 753 | 0.3939 | 0.1214 | 0.236 |
| DE_202507 | val | neighbor_majority_50km_lag1 | 2387 | 713 | 28 | 78 | 740 | 0.2642 | 0.0365 | 0.0482 |
| DE_202507 | val | local_pm25_rise_lag1 | 3098 | 2 | 38 | 193 | 1012 | 0.1645 | 0.0362 | 0.0942 |
| CZ_202507 | val | neighbor_majority_50km_lag1 | 645 | 278 | 93 | 15 | 447 | 0.8611 | 0.1722 | 0.1429 |
| CZ_202507 | val | local_pm25_rise_lag1 | 865 | 58 | 128 | 50 | 574 | 0.7191 | 0.1823 | 0.3067 |
| PL_202601 | test | neighbor_majority_50km_lag1 | 648 | 893 | 35 | 17 | 415 | 0.6731 | 0.0778 | 0.0859 |
| PL_202601 | test | local_pm25_rise_lag1 | 1539 | 2 | 83 | 54 | 994 | 0.6058 | 0.0771 | 0.1169 |
| DE_202601 | test | neighbor_majority_50km_lag1 | 2374 | 715 | 110 | 124 | 1464 | 0.4701 | 0.0699 | 0.155 |
| DE_202601 | test | local_pm25_rise_lag1 | 3072 | 17 | 138 | 208 | 1886 | 0.3988 | 0.0682 | 0.1985 |
| CZ_202601 | test | neighbor_majority_50km_lag1 | 667 | 256 | 85 | 15 | 453 | 0.85 | 0.158 | 0.1163 |
| CZ_202601 | test | local_pm25_rise_lag1 | 905 | 18 | 109 | 39 | 620 | 0.7365 | 0.1495 | 0.2216 |
| PL_202607 | test | neighbor_majority_50km_lag1 | 639 | 898 | 24 | 65 | 308 | 0.2697 | 0.0723 | 0.2117 |
| PL_202607 | test | local_pm25_rise_lag1 | 1530 | 7 | 59 | 143 | 715 | 0.2921 | 0.0762 | 0.1892 |
| DE_202607 | test | neighbor_majority_50km_lag1 | 2358 | 709 | 52 | 64 | 1027 | 0.4483 | 0.0482 | 0.05 |
| DE_202607 | test | local_pm25_rise_lag1 | 3061 | 6 | 107 | 151 | 1307 | 0.4147 | 0.0757 | 0.0917 |
| CZ_202607 | test | neighbor_majority_50km_lag1 | 616 | 294 | 93 | 28 | 401 | 0.7686 | 0.1883 | 0.2295 |
| CZ_202607 | test | local_pm25_rise_lag1 | 840 | 70 | 127 | 63 | 527 | 0.6684 | 0.1942 | 0.3387 |

## Limits

These are selected station-day associations, not fitted prediction skill or causal attribution. The 2026 data have already been inspected in earlier diagnostics; confirmation is temporal replication, not a pristine untouched test. Fixed definitions are recorded before extracting any 2026 precursor results. Multiple exploratory features/bins have unadjusted intervals; no feature selection, tuning or training is performed. Temporal observation cutoffs do not certify delivery by issuance: reporting/revision latency is unknown. Forecast caches use previous_day1 fixed-lead metadata, but do not retain release/delivery timestamps; forecast availability remains provisional. ERA5 and future measured pollution never enter features or matching. Source event labels retain their three-hour 06–08 baseline and retrospective future peak. Matching on the pre-issue baseline can induce regression-to-the-mean; association does not imply additional skill beyond local history. Same-country, selected-station neighborhoods omit cross-border and unavailable stations. Clean-cache QC is inherited; independent validity/instrument verification is unresolved. Missing signals are unknown, never zero. January and July are two-month comparisons, not full annual seasonality.

Feature validity requires >=2 originally observed values in each three-hour AQ window, and >=2 usable neighbors for neighborhood summaries. Controls are non-rises matched within station/month using only a pre-issue PM25 median (±5). Unknown signals are excluded from rule metrics, with availability denominators explicit. Rule events are station-days, not hourly exceedances or distinct regional episodes. Severe-rule false alarms include smaller rises, so severity-specific rates have different negative classes. Uncertainty is fixed-match crossed station/three-day-block resampling, at least five stations and five blocks; intervals omitted for insufficient support. Feature-specific available-case means need not compare identical cohorts. Full severity tables and 25/50/100km, 0/1/3h sensitivity are in CSVs. No model execution, training or downloads. Existing results preserved.

[Primary association figure](primary_associations.png)


## Local and neighbor warnings on identical available days

| case | split | rule | available_days | base_event_rate | precision | precision_lift | recall | false_alarm_rate |
|---|---|---|---|---|---|---|---|---|
| CZ_202501 | train | neighbor_majority_50km_lag1 | 635 | 0.8598 | 0.8471 | 0.9851 | 0.1319 | 0.1461 |
| CZ_202501 | train | local_pm25_rise_lag1 | 635 | 0.8598 | 0.7961 | 0.9259 | 0.1502 | 0.236 |
| CZ_202507 | val | neighbor_majority_50km_lag1 | 601 | 0.8303 | 0.86 | 1.0358 | 0.1723 | 0.1373 |
| CZ_202507 | val | local_pm25_rise_lag1 | 601 | 0.8303 | 0.7686 | 0.9257 | 0.1864 | 0.2745 |
| CZ_202601 | test | neighbor_majority_50km_lag1 | 655 | 0.8046 | 0.8586 | 1.0671 | 0.1613 | 0.1094 |
| CZ_202601 | test | local_pm25_rise_lag1 | 655 | 0.8046 | 0.7315 | 0.9091 | 0.1499 | 0.2266 |
| CZ_202607 | test | neighbor_majority_50km_lag1 | 579 | 0.7962 | 0.7759 | 0.9745 | 0.1952 | 0.2203 |
| CZ_202607 | test | local_pm25_rise_lag1 | 579 | 0.7962 | 0.6972 | 0.8756 | 0.2148 | 0.3644 |
| DE_202501 | train | neighbor_majority_50km_lag1 | 2368 | 0.6115 | 0.4627 | 0.7567 | 0.0428 | 0.0783 |
| DE_202501 | train | local_pm25_rise_lag1 | 2368 | 0.6115 | 0.4667 | 0.7632 | 0.0483 | 0.087 |
| DE_202507 | val | neighbor_majority_50km_lag1 | 2386 | 0.3215 | 0.2642 | 0.8217 | 0.0365 | 0.0482 |
| DE_202507 | val | local_pm25_rise_lag1 | 2386 | 0.3215 | 0.1667 | 0.5185 | 0.0326 | 0.0772 |
| DE_202601 | test | neighbor_majority_50km_lag1 | 2358 | 0.6628 | 0.4701 | 0.7092 | 0.0704 | 0.156 |
| DE_202601 | test | local_pm25_rise_lag1 | 2358 | 0.6628 | 0.4016 | 0.6058 | 0.0653 | 0.1912 |
| DE_202607 | test | neighbor_majority_50km_lag1 | 2354 | 0.4575 | 0.4483 | 0.9798 | 0.0483 | 0.0501 |
| DE_202607 | test | local_pm25_rise_lag1 | 2354 | 0.4575 | 0.4465 | 0.976 | 0.0659 | 0.0689 |
| PL_202501 | train | neighbor_majority_50km_lag1 | 648 | 0.7685 | 0.6066 | 0.7893 | 0.0743 | 0.16 |
| PL_202501 | train | local_pm25_rise_lag1 | 648 | 0.7685 | 0.6379 | 0.8301 | 0.0743 | 0.14 |
| PL_202507 | val | neighbor_majority_50km_lag1 | 646 | 0.5495 | 0.42 | 0.7643 | 0.1183 | 0.1993 |
| PL_202507 | val | local_pm25_rise_lag1 | 646 | 0.5495 | 0.3608 | 0.6566 | 0.0986 | 0.2131 |
| PL_202601 | test | neighbor_majority_50km_lag1 | 647 | 0.6955 | 0.6731 | 0.9677 | 0.0778 | 0.0863 |
| PL_202601 | test | local_pm25_rise_lag1 | 647 | 0.6955 | 0.5962 | 0.8571 | 0.0689 | 0.1066 |
| PL_202607 | test | neighbor_majority_50km_lag1 | 637 | 0.5196 | 0.2727 | 0.5249 | 0.0725 | 0.2092 |
| PL_202607 | test | local_pm25_rise_lag1 | 637 | 0.5196 | 0.1829 | 0.352 | 0.0453 | 0.219 |

Rates and precision lift are point estimates without confidence intervals. Precision lift uses prevalence on the exact same available days. Full 0/1/3-hour-delay, 25/50/100km and severity results remain in the CSVs; they are exploratory, not tuned on test.

Execution: 3:34 elapsed, peak RSS 595,812 KiB (~582 MiB). Eleven unit tests passed. Output coverage, matching, missingness, warning denominators, common cohorts and bootstrap intervals verified; primary figure visually inspected.
