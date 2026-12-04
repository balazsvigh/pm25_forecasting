# AGENTS.md — PM2.5 Forecasting Research Project

> **Project memory and engineering contract for Codex.** Last consolidated: 2026-10-08. This file reconstructs the extensive ChatGPT collaboration and user-provided terminal outputs. **Historical logs are not a substitute for inspecting the repository.** Where facts are uncertain or scripts were generated in conversation but not verified on disk, this is explicitly noted. Do not invent missing results.

## 0. Mission, boundaries and immediate priorities

Build and rigorously evaluate a European multi-station **next-24-hour hourly PM2.5 forecasting system**. At **08:00 UTC every day**, predict PM2.5 for **09:00 UTC through 08:00 UTC the following day**, using the preceding 48 hours of observed air quality and weather, available weather forecasts, and optionally station/static and future-calendar context. Model usefulness must be judged beyond global MAE: specifically assess elevated pollution, rapid post-issue rises, physical plausibility, spatial consistency, uncertainty, and whether events were foreseeable at issuance time.

The project began with approximately 2025–2026 data and expanded to country-level datasets spanning nominally **2022–2026**. Not every station or country has complete coverage of those years. The **current combined expanded dataset** is `datasets_2022_2026/europe_previous_runs_context/processed/` with **461,194 samples**; the original combined context dataset is `datasets/europe_previous_runs_context/processed/` with **187,500 samples**. Do not conflate them or their results.

Immediate research priorities:
1. Finish/verify the four expanded-data TCN context experiments (`none`, `static`, `calendar`, `all`); preserve separate outputs and logs.
2. Run comparable diagnostics on identical test examples for all models.
3. Investigate *causes* of post-08:00 PM2.5 rises across the full severity range, not just extreme spikes.
4. Enrich events with **observed future PM10, NO2, O3**, actual meteorology, neighboring stations, and eventually independent fire/smoke evidence; distinguish correlation/signatures from attribution.
5. Audit train/validation/test temporal boundaries, seasonal shift, missingness, leakage, QC, station selection, and baseline comparability before optimizing architecture.
6. Keep processing memory bounded on WSL/laptop; avoid duplicating massive tensors.

## 1. Working environment and repository

Historical working directory: `/home/balazs/pm25_forecasting` (WSL/Linux). User commonly activates `source .venv_pm25/bin/activate`. Verify `which python`, `python -c 'import torch; print(torch.__version__, torch.cuda.is_available())'`, and GPU architecture before training. Machine has an **NVIDIA GeForce MX350, compute capability 6.1**. A PyTorch build that supports only sm_70+ fails with `CUDA error: no kernel image is available for execution on the device`. A compatible earlier environment had **PyTorch 2.5.1+cu118 / CUDA 11.8** and successfully executed MX350 matrix multiplication. **Do not assume every `python` is the virtualenv interpreter.** No guaranteed dedicated server or cloud GPU.

Important observed scripts (inspect actual implementations and CLI help):
- `train_pm25_tcn.py` — TCN training, four context modes, evaluation, checkpoints, prediction NPZ.
- `train_pm25_gru.py` — GRU training, same forecasting task.
- `train_pm25_baselines.py` — baseline experiments including XGBoost.
- `train_pm25_baselines_context_lowram.py` — low-RAM baseline variant.
- `build_multicountry_dataset.py` — combines country processed datasets.
- `add_pm25_context_features.py` — adds station and future-calendar context.
- `filter_pm25_stations.py` — station selection/filtering.
- `inspect_europe_dataset.py` — dataset inspection.
- `diagnose_pm25_models.py` — model-level diagnostic evaluator.
- `diagnose_pm25_onsets.py` — post-issue onset diagnostics.
- `diagnose_pm25_event_causes.py` — broad rise severity, weather signatures and model failure diagnostics; it was supplied as a generated file in prior conversation, **verify that it is present in the repository**.

Other acquisition/preparation scripts may exist; discover with `find . -maxdepth 3 -type f`, `rg`, `--help` and git history. Do not fabricate script names or flags.

## 2. Forecast definition and temporal semantics

- Forecast issue/decision time: **08:00 UTC**, every day, per station.
- Forecast target: **24 hourly observed PM2.5 values**, starting at 09:00 UTC, ending at 08:00 UTC next day.
- Historical input: **48 hourly steps** ending at or before the 08:00 issue time (verify precise indexing in code).
- Future weather: **24 hourly forecast steps** from Open-Meteo Previous Runs; configuration reports `forecast_model=best_match`, `fixed_weather_lead_hours=24`, `previous_day=1`. Verify issuance/availability semantics carefully: no weather information produced after the forecast issue may enter model inputs.
- Timestamp columns include `t0` (decision time) and `target_start`. `t0` was empirically checked on 28,354 old test examples: **every issue hour was 08**.
- All displayed issue/onset hours are **UTC**, not local time; local clock/seasonal interpretation requires explicit timezone conversion. For forecast horizon indexing, hour 1 = 09:00 UTC, hour 14 = 22:00 UTC. Beware off-by-one errors.
- Masks are first-class: do not replace unobserved values with zero without retaining/using missingness masks.
- Avoid leakage from future measured pollutants, reanalysis weather, future target masks, target-derived features, and globally fitted scalers.

## 3. Data sources and acquisition history

### 3.1 EEA air quality

Source: European Environment Agency air-quality downloads, accessed through `https://eeadmz1-downloads-api-appservice.azurewebsites.net/ParquetFile/urls` (POST JSON). A historically tested request used fields `countries`, `cities`, `pollutants`, `dataset`, `aggregationType`, `dateTimeStart`, `dateTimeEnd`, `source`. The response was BOM-prefixed CSV-like text with header `ParquetFileUrl`, **not JSON**. It can return HTTP 200 with no URLs. A successful URL query **does not mean the returned Parquet contains the requested historical year**.

Concrete HU tests for 2022 PM2.5:
- `dataset=1, aggregationType=hour`: 13 URLs, including `https://eeadmz1batchservice02.blob.core.windows.net/airquality-p/HU/SPO-HU0057A_06001_100.parquet`.
- `dataset=2, aggregationType=day`: 17 URLs from `airquality-p-e1a`.
- `dataset=1, day`; `dataset=2, hour`; both `var` combinations: 0 URLs in that test.
- Downloaded HU hourly Parquet for `HU0057A`: **14,398 rows**, `AggType=hour`, first rows from **2025-01-01**, **zero 2022 rows** despite querying for 2022.
- Early combined HU cache `cache/clean/aq_HU_2021-12-29_2026-09-03_13stations.parquet` had 461,158 total rows, but actual observed PM2.5 was sparse in 2022–2024: **4,395 / 4,103 / 4,057** valid hourly observations across 13 stations, versus **103,225 in 2025** and **71,110 in partial 2026**. Individual station-years often had ~300–360 values rather than ~8,760; these were not full hourly series. This made HU historical data inappropriate for the desired consistent expanded study.
- The user explicitly decided **not to require Hungary** in the expanded dataset: *use what is actually available from EEA*. Never silently fill missing years, and do not imply nominal date ranges equal coverage.
- Expanded data provenance from one country `feature_names.json`: `aq_source = "EEA dataset=2 verified/E1a + dataset=1 UTD/E2a / ParquetFile/urls"`. Older combined data metadata reported `EEA dataset=1 / ParquetFile/urls`.
- Quality control: **retain only EEA `Validity == 1`**, remove negative PM2.5, **no unconditional upper cutoff**. PM2.5/PM10 plausibility QC: if PM2.5 >= 50 µg/m³ and PM2.5 exceeds `1.5 * PM10 + 20 µg/m³`, flag PM2.5 as NaN. Verify exact implementation and log how many observations are dropped. High values may be genuine fires/dust episodes; do not remove merely because extreme.
- Raw EEA tables may contain `Start`, `End`, `Value`, `AggType`; verify station IDs, pollutant codes, timestamps and units. Check duplicate measurements, DST/UTC, validity, station metadata and aggregation semantics.

### 3.2 Weather

- Historical weather: **Open-Meteo ERA5**.
- Future weather: **Open-Meteo Previous Runs fixed-lead forecasts**; original pipeline described as `best_match`, lead 24h.
- Future forecast missingness must be inspected; one DE example had `future_weather_missing_fraction = 0.833333` (five of six future weather features missing on average, depending on mask definition), while the old combined dataset's first rows had `0.0`. This is a significant distribution/coverage difference to investigate.
- Weather forecast is not the same as subsequently observed meteorology. **For event cause diagnosis, use actual post-issue meteorology as retrospective evidence only**, not as input to the 08:00 forecast.

## 4. Per-country processed dataset schema

Example: `datasets_2022_2026/DE_previous_runs/processed/`.

Observed DE dataset `samples_all_stations.npz`:
```
X_hist             (162912, 48, 10) float32
X_hist_mask        (162912, 48, 10) float32
X_weather_fc       (162912, 24, 6)  float32
X_weather_fc_mask  (162912, 24, 6)  float32
y                  (162912, 24)     float32
y_mask             (162912, 24)     float32
station_idx        (162912,)        int32
t0                 (162912,)        datetime64[us]
target_start       (162912,)        datetime64[us]
```

`sample_index.csv` per country has 8 fields: `station_id`, `decision_time_utc`, `target_start_utc`, `target_end_utc`, `history_missing_fraction_raw`, `future_weather_missing_fraction`, `target_valid_hours`, `target_missing_hours`. Sample DE start `2023-08-24T08:00:00+00:00`; not every country begins in 2022. The example DE record had 23/24 valid target hours.

History features, exact order:
```
pm2_5, pm10, no2, o3,
temperature_2m, relative_humidity_2m, pressure_msl,
precipitation, wind_u_10m, wind_v_10m
```
Future weather features, exact order:
```
temperature_2m_fc, relative_humidity_2m_fc, pressure_msl_fc,
precipitation_fc, wind_u_10m_fc, wind_v_10m_fc
```

`history_hours=48`, `horizon_hours=24`, `short_gap_interp_hours=2`. History: interpolate only short **internal** gaps; long gaps stay NaN, original-observation mask preserved. Future weather: no interpolation, missing remains NaN with mask. Target: no interpolation; `y_mask` used for masked training/evaluation. Stations retained even if optional covariates (PM10, NO2, O3) are entirely unavailable.

## 5. Combined multi-country datasets

### 5.1 Original combined context dataset

`datasets/europe_previous_runs_context/processed/` contained:
`context_feature_names.json`, `context_metadata.json`, `feature_names.json`, `multicountry_metadata.json`, `sample_index.csv`, `samples_all_stations.npz`, `stations.csv`.

Observed NPZ shapes:
```
X_hist              (187500,48,10)
X_hist_mask         (187500,48,10)
X_weather_fc        (187500,24,6)
X_weather_fc_mask   (187500,24,6)
y                   (187500,24)
y_mask              (187500,24)
station_idx         (187500,)
station_idx_global  (187500,)
country_idx         (187500,)
t0                  (187500,)
target_start        (187500,)
X_static_context    (187500,23)
X_calendar_fc       (187500,24,29)
```
Metadata reported **9 countries** `HU, PL, RO, SI, SK, CZ, DE, AT, HR`, **311 stations**. Do not assume these remain the countries/stations in expanded data. Country index mappings must be read from metadata, not assumed alphabetic.

Old static features (23): `latitude`, `longitude`; country one-hot `at, cz, de, hr, hu, pl, ro, si, sk, unknown`; station-type one-hot `background, industrial, traffic, unknown`; area-type one-hot `rural, rural_nearcity, rural_regional, rural_remote, suburban, unknown, urban`.

Calendar features (29): `hour_sin`, `hour_cos`, `dow_sin`, `dow_cos`, weekday one-hots Monday–Sunday, `is_weekend`, `is_sunday`, `month_sin`, `month_cos`, month one-hots January–December, `doy_sin`, `doy_cos`. Derive from **target timestamps** known at issue time, never from observed future pollution.

### 5.2 Expanded combined context dataset — current

`datasets_2022_2026/europe_previous_runs_context/processed/samples_all_stations.npz` was verified to contain:
```
X_hist              (461194,48,10)
X_hist_mask         (461194,48,10)
X_weather_fc        (461194,24,6)
X_weather_fc_mask   (461194,24,6)
y                   (461194,24)
y_mask              (461194,24)
station_idx         (461194,)
station_idx_global  (461194,)
country_idx         (461194,)
t0                  (461194,)
target_start        (461194,)
X_static_context    (461194,22)
X_calendar_fc       (461194,24,29)
```
The 22 vs 23 static dimensions are expected if HU country indicator is absent, but **verify expanded `context_feature_names.json` before asserting the exact reason**. Expanded combined train/validation/test sample counts reported by TCN: **309,768 / 75,051 / 76,375**. Old counts: **130,903 / 28,243 / 28,354**.

**Important path gotcha:** `--dataset-dir` takes the parent `datasets/.../europe_previous_runs_context`, while the actual NPZ lives inside `processed/`. A previous attempt to open `datasets/europe_previous_runs_context/samples_all_stations.npz` failed with FileNotFoundError; correct path includes `/processed/`.

### 5.3 Combining datasets

Use `build_multicountry_dataset.py` and `add_pm25_context_features.py` only after inspecting their actual argument interfaces. The exact invocation was not preserved in the available conversation. Validate every output array has equal sample count, station indices are globally consistent, sample_index rows align exactly with NPZ rows, and country mappings/static context are correct. Never simply concatenate country-local `station_idx` without remapping. Process country-by-country or chunk-by-chunk to prevent OOM. Persist metadata, source provenance and reproducibility parameters.

## 6. Modeling history and results

**All metrics are µg/m³ for PM2.5 where appropriate.** These are reported test results from user-provided logs, not rerun by Codex. Comparisons across old and expanded datasets are **not controlled apples-to-apples comparisons** because time windows, stations, seasonality, target distributions and possibly missingness differ. Comparisons within the same split are more meaningful. Check model output directories before treating them as final.

### 6.1 Original dataset — GRU

`train_pm25_gru.py`, representative settings: `--epochs 120 --batch-size 128 --hidden-size 96 --num-layers 2 --dropout 0.15 --lr 0.001`. Early stopping and LR reductions occurred.

| Mode | Parameters | Best epoch | Test MAE | Test RMSE | Median AE |
|---|---:|---:|---:|---:|---:|
| calendar | 214,073 | 13 | 2.335455 | 3.868111 | 1.543755 |
| static | 210,137 | 11 | **2.242562** | **3.717896** | **1.494651** |

Note: both historical commands pointed at `results/europe_gru_context_calendar`, even though second run used `--context-mode static`; **output directory collision / overwriting risk**. Later diagnostics labeled a run `gru_static` at that path. Verify saved config/checkpoint, not directory name alone. Train losses continued decreasing while validation plateaued or worsened; early stopping selected earlier epochs.

### 6.2 Original dataset — TCN

`train_pm25_tcn.py` representative settings: `--channels 64 --levels 4 --kernel-size 3 --dropout 0.15 --batch-size 128 --epochs 120 --lr 0.001`. Logged TCN receptive field **61 steps** (verify derivation in implementation); 48-hour history. Four intended context modes: `none`, `static`, `calendar`, `all`.

| Mode | Parameters | Best epoch | Test MAE | Test RMSE | Median AE |
|---|---:|---:|---:|---:|---:|
| none | 209,337 | 17 | 2.247988 | 3.748340 | 1.499015 |
| static | 210,809 | 12 | 2.266069 | **3.711140** | 1.554379 |

A TCN no-context run's terminal closed. Its result directory originally had only `best_model.pt`, `scalers.json`, `split.json`, not complete test prediction artifacts. A subsequent run reproduced/evaluated it. **Do not assume `best_model.pt` alone provides the predictions**; ensure evaluator can reconstruct or generate them safely. Some scripts may load checkpoint with `torch.load(..., weights_only=False)` and emit security FutureWarning; only load trusted project checkpoints, prefer safe loading when compatible.

### 6.3 Original dataset — XGBoost baseline and diagnostics

Baseline diagnostic run `results/europe_baselines_context_all` was labeled `xgboost` with prediction array `pred_xgboost`. Global original-data test comparison (each **668,766 valid hourly target labels**, same test sample alignment):

| Model | MAE | RMSE | Median AE | Bias (pred−true) | Underprediction rate |
|---|---:|---:|---:|---:|---:|
| XGBoost | 2.3943 | 3.7768 | 1.6941 | +0.3342 | 0.3965 |
| GRU static | **2.2426** | 3.7179 | **1.4947** | −0.2071 | 0.4766 |
| TCN static | 2.2661 | **3.7111** | 1.5544 | +0.0536 | 0.4208 |
| TCN none | 2.2480 | 3.7483 | 1.4990 | −0.3276 | 0.4733 |

A global MAE near 2.25 does **not** imply useful peak prediction. Analyze conditional errors and threshold event detection.

Original test true-hourly PM2.5 exceedance counts: ≥15: **60,823**; ≥25: **7,537**; ≥35: **1,447**; ≥50: **272**. Example recall at ≥25: XGBoost **0.1651**, GRU static **0.2212**, TCN static **0.1396**, TCN none **0.1191**. At ≥35 recall was at most ~0.054 for XGBoost, ~0.019 for GRU, ~0.012 for TCNs. At ≥50 GRU recall **0**, TCN static **0.0037**, TCN none **0.0074**, XGBoost **0.0441**. High-value underprediction was severe. Do not interpret high precision alone as success when recall is near zero.

### 6.4 Expanded dataset — TCN

Expanded 2022–2026 training command:
```bash
cd ~/pm25_forecasting
source .venv_pm25/bin/activate
python train_pm25_tcn.py \
  --dataset-dir datasets_2022_2026/europe_previous_runs_context \
  --out-dir results/europe_2022_2026_tcn_static \
  --context-mode static \
  --epochs 120 --batch-size 128 --channels 64 --levels 4 \
  --kernel-size 3 --dropout 0.15 --lr 0.001
```
Reported complete results:

| Mode | Best epoch | Test MAE | Test RMSE | Median AE | Status |
|---|---:|---:|---:|---:|---|
| none | 31 | 4.0161 | 7.5905 | **2.1012** | complete (from prior analysis of training log) |
| static | 21 | **3.9781** | **7.5187** | 2.1280 | complete |
| calendar | — | — | — | — | was running when last discussed |
| all | — | — | — | — | was queued when last discussed |

The static-context improvement vs none is small (~0.95% MAE and RMSE). Median AE is slightly better for none. Expanded static model had best validation MAE around **2.857**, but test MAE **3.978**: investigate split/time/season/station shift and label distribution before attributing gap to model capacity. Expanded dataset is much harder than the old test distribution, but cause of change is **not proven**. Do not invent calendar/all results; inspect logs/files.

Suggested sequential launcher `train_all_tcn_contexts.sh`:
```bash
#!/usr/bin/env bash
set -euo pipefail
cd "$HOME/pm25_forecasting"
source .venv_pm25/bin/activate
mkdir -p results
for MODE in none static calendar all; do
  OUT="results/europe_2022_2026_tcn_${MODE}"
  echo "START $MODE $(date)"
  /usr/bin/time -v python train_pm25_tcn.py \
    --dataset-dir datasets_2022_2026/europe_previous_runs_context \
    --out-dir "$OUT" --context-mode "$MODE" \
    --epochs 120 --batch-size 128 --channels 64 --levels 4 \
    --kernel-size 3 --dropout 0.15 --lr 0.001 \
    2>&1 | tee "${OUT}_training.log"
  echo "FINISH $MODE $(date)"
done
```
Runs strictly sequentially; `pipefail` stops on failure; preserve distinct output directories and logs. If training is interrupted, do not silently overwrite an existing best checkpoint; inspect resume semantics.

## 7. Resource failures and solutions

### 7.1 CPU RAM / OOM

The first expanded TCN attempt was killed with shell message `Killed`. `/usr/bin/time -v` reported **signal 9**, peak RSS **6,946,148 kB (~6.6 GiB)** after ~26s, suggesting system/WSL memory limit or OOM killer. Do not claim GPU VRAM was the cause without evidence. A subsequent memory-reworked script got to model forward with RSS **3,267,232 kB (~3.1 GiB)**; this supports that the RAM reduction worked at least through initialization, not necessarily that the full training completed. Avoid materializing multiple float64 copies, eager full-dataset tensors on GPU, repeated train/val/test copies, large DataFrame intermediates, and per-worker dataset replication. Consider lazy memory-mapped or chunked access, appropriate float32, explicit garbage collection only when useful, small DataLoader workers, and profiling peak RSS. Note: compressed NPZ cannot be directly memory-mapped in the same way as `.npy`; a memory-conscious format migration may help but preserve schema and reproducibility.

### 7.2 CUDA architecture mismatch

With the wrong Python/PyTorch (outside venv), CUDA initialization warned: MX350 sm_61 unsupported by installed torch, supported architectures sm_70 through sm_120; forward pass crashed at `torch.cat` with `torch.AcceleratorError: CUDA error: no kernel image is available for execution on the device`. The user confirmed **they were not in the venv**. First response should be to activate `.venv_pm25` and verify torch CUDA architecture, **not rewrite the model**. Compatible older test: PyTorch `2.5.1+cu118`, CUDA `11.8`, GPU `NVIDIA GeForce MX350`, actual GPU matrix multiplication succeeded.

### 7.3 Other operational lessons

- Long jobs can lose terminal output; log with `tee`, preferably also machine-readable metrics/history and resolved run config.
- Keep separate `out-dir` per model and mode; avoid accidental overwrite.
- Do not confuse train/validation sample count with **valid hourly label count**. A test with 28,354 daily samples can have 668,766 valid hourly labels due to missing targets.
- Report seeds, hardware, runtime, early-stopping selection metric, optimizer/scheduler, best epoch, and training state.
- FutureWarning about unsafe `torch.load` is not the cause of training failure; treat checkpoint trust separately.

## 8. Diagnostics: what was built and learned

### 8.1 `diagnose_pm25_models.py`

Original command:
```bash
python diagnose_pm25_models.py \
  --dataset-dir datasets/europe_previous_runs_context \
  --run xgboost=results/europe_baselines_context_all \
  --run gru_static=results/europe_gru_context_calendar \
  --run tcn_static=results/europe_tcn_context_static \
  --run tcn_none=results/europe_tcn_context_none \
  --out-dir results/pm25_model_diagnostics
```
It aligned 28,354 test samples per model, evaluated 668,766 valid labels, global metrics and threshold event metrics. Inspect current implementation for plotting, per-hour, per-country, and output file details. Never compare models unless `t0`, station IDs, test indices and target masks are identically aligned.

### 8.2 `diagnose_pm25_onsets.py`

Question: are high PM2.5 misses driven by pollution increases **after** the 08:00 issue, or by high pollution already visible at 08:00? A historical run aligned four models on the old dataset. Among true high *target-hour* observations, post-issue onset fractions were:

| Threshold (µg/m³) | True target hours | Post-issue onset fraction | Mean issue PM2.5 | Mean issue→target change |
|---|---:|---:|---:|---:|
| 15 | 60,823 | 47.54% | 15.6682 | +4.2253 |
| 25 | 7,537 | 79.57% | 18.6955 | +13.3332 |
| 35 | 1,447 | 89.50% | 20.1185 | +27.1109 |
| 50 | 272 | 88.60% | 21.9964 | +57.6631 |

Median first threshold crossing was 1, 6, 7, 11 forecast hours respectively. Another historical episode-level analysis reportedly found **83.2% of distinct ≥25 episodes** and **90.8% of ≥35/≥50 episodes** began after 08:00. **Episode counts and target-hour counts have different denominators**: never merge these fractions or claim they are identical. Examples previously noted: `DESL012` ~9.12→298.65, `CZ0SROR` ~9.2→219.6; these require raw-source QC before causal interpretation.

At ≥25, GRU static for pre-existing high events: 1,540 target hours, MAE **11.5404**, persistence MAE **7.8285**, event recall **0.4214**; post-issue onset: 5,997 target hours, MAE **14.4891**, persistence MAE **16.3626**, recall **0.1698**. This shows **even some already-high cases are handled worse than persistence**, whereas models can beat persistence on newly rising cases while still substantially underpredicting them. The comparison is conditional on observed future targets, not a deployment-time event classifier.

**Crucial conceptual distinction:** “post-issue onset” does not automatically mean “unpredictable.” Atmospheric precursors and forecast meteorology may contain predictive signals. Conversely, unexpected fires/local sources cannot be inferred from future measurements at issue time. Separate hindsight classification from operational forecastability.

### 8.3 `diagnose_pm25_event_causes.py` — expanded dataset

Historical command:
```bash
python diagnose_pm25_event_causes.py \
  --dataset-dir datasets_2022_2026/europe_previous_runs_context \
  --run tcn_static=results/europe_2022_2026_tcn_static \
  --out-dir results/europe_2022_2026_event_causes
```
Output: aligned **76,375/76,375** static TCN test predictions; processed **461,194** total daily samples; **449,624 usable** for rise extraction; **286,493 rises (63.7%)** under a broad event definition. The prior script was described as using an increase of at least **3 µg/m³ and 25%** relative to 08:00; **verify exact code, NaN behavior and event logic**. The denominator is usable station-days, not unique atmospheric episodes. Do not call all 3 µg/m³ increases anomalous.

Full expanded dataset rise severity (all usable station-days, not just test):

| Rise bin µg/m³ | Count | Median rise | Mean rise | Median peak | Median onset horizon h | Median peak horizon h | Median issue PM2.5 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 3–5 | 54,696 | 3.987 | 3.925 | 10.786 | 12 | 15 | 6.870 |
| 5–10 | 98,609 | 7.000 | 7.184 | 15.540 | 10 | 14 | 8.300 |
| 10–15 | 53,028 | 12.000 | 12.174 | 21.970 | 10 | 14 | 9.730 |
| 15–25 | 45,569 | 18.600 | 19.014 | 30.300 | 10 | 14 | 11.143 |
| 25–40 | 20,688 | 30.190 | 30.938 | 45.113 | 11 | 14 | 13.800 |
| 40+ | 13,903 | 54.757 | 65.268 | 77.000 | 11 | 14 | 17.554 |

Reported median rise rates for these bins: **0.262, 0.494, 0.871, 1.363, 2.196, 4.164 µg/m³/h** respectively (verify exact rate definition). Typical peak horizon ~14 corresponds to **22:00 UTC**, consistent with potential evening/night meteorological mechanisms but **not proof of any cause**. Peak horizon can differ from onset horizon; event extraction must be audited for baseline choice, threshold crossing, and missing hours.

Heuristic signature counts from that run:

| Signature | Count | Median rise | Median peak |
|---|---:|---:|---:|
| unclassified | 187,136 | 9.400 | 19.972 |
| humidity_rise | 67,443 | 9.000 | 18.400 |
| precipitation_present | 44,509 | 8.000 | 16.100 |
| low_wind | 10,306 | 11.000 | 22.200 |
| humid_stagnant | 7,310 | 12.718 | 25.100 |

**Counts may overlap** if signature flags are non-exclusive: verify before summing or treating them as mutually exclusive classes. Precipitation presence is not a demonstrated cause of a PM2.5 increase; humidity may affect hygroscopic growth/optical sensors or atmospheric mixing, and low wind may indicate stagnation. These are weak correlates, not causal labels. An unclassified majority means no robust mechanism was identified.

Expanded static TCN **test-set model error conditional on observed rise magnitude**:

| Rise bin | Test station-days | Mean hourly MAE within sample | Median sample MAE | Bias | Median underprediction at observed peak | Fraction peak underpredicted by ≥10 |
|---|---:|---:|---:|---:|---:|---:|
| 3–5 | 9,248 | 1.844 | 1.572 | +0.284 | 2.627 | 0.007 |
| 5–10 | 15,459 | 2.862 | 2.388 | −0.480 | 5.388 | 0.109 |
| 10–15 | 8,346 | 4.373 | 3.686 | −1.536 | 9.797 | 0.481 |
| 15–25 | 7,568 | 6.315 | 5.351 | −3.088 | 15.420 | 0.806 |
| 25–40 | 3,560 | 9.300 | 7.838 | −5.593 | 24.519 | 0.931 |
| 40+ | 2,345 | 16.520 | 13.234 | −12.767 | 46.090 | 0.981 |

This is a **strong conditional failure pattern**, not proof that the model is uniformly poor. Selection by observed peak creates retrospective conditioning; when diagnosing deployment value, also report false alarms, calibration, and metrics on all forecast cases.

Reported outputs included `events.csv`, `severity_summary.csv`, `signature_summary.csv`, `onset_hour_summary.csv`, `model_by_rise_bin.csv`, `model_event_metrics.csv`, `country_summary.csv`, `station_summary.csv`, `top_events.csv`, and plots; verify filenames against actual code and files. `events.csv` is intended as one row per station-day/forecast issue with rise and covariate descriptors.

## 9. The critical unsolved scientific problem: what causes the rises?

The project must go beyond asking whether TCN predicts spikes. The user wants **empirical explanation** of both moderate and extreme post-08:00 increases: fires? fog/humidity? combustion? traffic? boundary-layer collapse? transport? dust? precipitation-related artifacts? industrial sources? instrument/QC errors? Do not assert one explanation without evidence.

Current processed NPZ contains future **PM2.5 targets** and future **weather forecasts**, but **does not contain actual future PM10/NO2/O3 observations**. The history has PM10/NO2/O3 only before issue time. Therefore the present `diagnose_pm25_event_causes.py` cannot robustly distinguish smoke, traffic/combustion, dust, or humidity artifacts. This limitation must be prominently disclosed.

### 9.1 Next-stage retrospective event enrichment

Build a reproducible, bounded-memory extractor that:
1. Reads existing `events.csv` and maps each station/date/time to raw or cleaned **EEA PM2.5, PM10, NO2, O3** observed hourly trajectories covering 08:00 through next-day 08:00 (optionally 24h before and after).
2. Reuses existing local downloaded EEA cache first. **Discover actual cache locations and schema** before downloading anything. Do not issue one network request per event; batch by country/station/date, cache downloads and retry safely.
3. Aligns all pollutant series by UTC, checks EEA validity, aggregation, units, gaps, and station identity. Missing pollutant values remain missing; never assume zero or absence of emissions.
4. Joins **actual** post-issue weather (humidity, temperature, wind speed/direction, precipitation, pressure), explicitly tagged as *retrospective observations/reanalysis*, and retains forecast weather separately for predictability studies.
5. Computes at baseline, onset, peak, and event end: PM2.5/PM10 ratio (only when valid and denominator positive), changes in PM10/NO2/O3, humidity and wind changes, wind components/direction, precipitation, event duration, peak rise, rise rate, repeated night patterns, and missingness/QC flags.
6. Calculates spatial coherence among geographically close stations using metadata coordinates and time windows; compare neighboring station trajectories and possible propagation. Define spatial/time thresholds explicitly and evaluate sensitivity. Do not infer a plume trajectory from sparse stations without corroboration.
7. Stratifies all rises: 3–5, 5–10, 10–15, 15–25, 25–40, 40+, with station-specific/seasonal percentile anomaly measures as an additional lens. A 5 µg/m³ rise from 3 differs from 5 on a 40 baseline.
8. Produces auditable per-event plots and summaries, event clusters/signature categories with **uncertainty/unknown** class, and tables by country, station, season, UTC/local hour, pollutant ratios, QC, and spatial coherence.
9. For fire attribution, optionally cross-reference independent satellite hotspots/fire radiative power, smoke plumes, and wind transport with correct dates/locations; do not label an event as fire-caused solely because PM2.5 rose.
10. Builds reproducible controls: non-event station-days matched by station, season, hour, baseline and meteorology. Quantify associations and confounding, not just cherry-picked top events.

### 9.2 Scientific cautions

- Evening/night increases may reflect boundary-layer collapse or domestic heating; local 22:00 can differ by timezone and daylight-saving season.
- High relative humidity can cause particle hygroscopic growth or optical PM sensor bias, but EEA station instruments vary; **verify instrument type** before attributing humidity artifacts.
- PM2.5 and PM10 co-rise is not uniquely smoke or dust; NO2/O3 are imperfect combustion/photochemical indicators.
- Some extremely large values may be genuine wildfire/industrial events or faulty measurements; audit raw QC, adjacent hours, PM10 consistency, neighboring stations, and sensor metadata.
- Do not equate post-08:00 increase with “a fire started at 10:00.” Earlier discussion explicitly noted an unforeseen fire after issuance would be fundamentally difficult to forecast, but the observed median peak is much later and the causes are unknown.
- Separate **causal diagnosis using future observations** from **operational forecasting using only issue-time information**. No hindsight features in training.

## 10. Evaluation framework Codex should implement/maintain

At minimum, for each model and the same aligned test subset:
- Global masked MAE, RMSE, median AE, signed bias, MAE distribution and tail quantiles; counts of valid station-days and hourly labels.
- Hour-of-horizon metrics (1–24), UTC hour and season/month; country, station, station type, area type.
- Error by true concentration bins and observed rise bins; report count, bias, underprediction ≥5/≥10, peak error and peak timing.
- Threshold event precision, recall, F1, false alarms, missed-event severity and lead-time; thresholds 15, 25, 35, 50 µg/m³ plus sensitivity analysis. Report both hourly and **distinct-episode** definitions separately.
- Compare **last-observed persistence**, diurnal/seasonal persistence, simple autoregressive/linear baselines, XGBoost, GRU and TCN. Persistence must use the value actually available at 08:00, not later observations.
- Pre-existing-high vs post-issue onset comparisons and rise magnitude. Event-onset definition must be explicit and resistant to missing observations.
- Distribution shift checks: train/val/test season and year coverage, station overlap, country mix, valid-label fraction, concentration tails, future weather missingness, and missing AQ covariates.
- Confidence intervals via station/day/episode-aware bootstrap rather than treating 24 adjacent hourly targets as independent. Use robust paired model comparisons.
- Predictive uncertainty and calibration if probabilistic forecasting is added; do not interpret deterministic predictions as calibrated risk.
- Per-station and per-event time-series visualizations, including input history, target, predictions, forecast meteorology and retrospectively observed explanatory covariates.

**Leakage warning:** If splitting by sample index after mixing countries/dates, inspect whether train/validation/test boundaries are truly chronological. Daily windows overlap in their 48h histories and 24h targets; ensure no target leakage across split boundaries. Station-level generalization is a separate experiment from future-time generalization; label them clearly. Fit all scalers/encoders on training only. Test must remain untouched for hyperparameter selection.

## 11. Concrete commands and inspections

Inspect expanded NPZ safely (loading a large compressed NPZ can allocate memory; access keys sequentially):
```bash
cd ~/pm25_forecasting
source .venv_pm25/bin/activate
python - <<'PY'
import numpy as np
p='datasets_2022_2026/europe_previous_runs_context/processed/samples_all_stations.npz'
with np.load(p, allow_pickle=False) as z:
    for k in z.files:
        a=z[k]
        print(f'{k:25s} {a.shape} {a.dtype}')
PY
```
Inspect country index and metadata:
```bash
python - <<'PY'
import json, pathlib
p=pathlib.Path('datasets_2022_2026/europe_previous_runs_context/processed')
for n in ['feature_names.json','context_feature_names.json','context_metadata.json','multicountry_metadata.json']:
    q=p/n
    if q.exists():
        print('\n',q)
        print(json.dumps(json.loads(q.read_text()),indent=2)[:10000])
PY
```
Verify time of issue from model predictions:
```bash
python - <<'PY'
import numpy as np, pandas as pd
p='results/europe_tcn_context_none/test_predictions.npz'
with np.load(p,allow_pickle=False) as z:
    print(z.files)
    t=pd.to_datetime(z['t0_test'])
    print(pd.Series(t.hour).value_counts().sort_index())
PY
```
For a completed expanded static run, use the cause diagnostic command in §8.3. After all four expanded runs complete, rerun the diagnostic with separate `--run` entries if the script supports repeated flags (historically supported): `tcn_none`, `tcn_static`, `tcn_calendar`, `tcn_all`. Verify output files exist first.

## 12. Codex engineering protocol

1. **Read this file and inspect the repository** before changing anything. Start with `git status`, `git log -5 --oneline`, `find`, `rg`, CLI `--help`, dataset metadata and current results. Treat this file as historical research memory, not a guaranteed snapshot of current code.
2. **Do not rewrite a working pipeline unnecessarily.** Propose small, testable patches; identify exact changed files and why.
3. Preserve array names/shapes/dtypes, feature order, time conventions, masks, station/global ID mapping, scaler metadata, prediction alignment and output compatibility unless a versioned migration is agreed.
4. Memory-aware by default. The expanded dataset is ~461k daily samples with substantial dense 48×10 and 24×6 tensors. Avoid duplicate arrays and huge joins. Add progress reporting and resume/checkpoint support for long processing.
5. Every new CLI should have `--help`, sensible defaults, configurable paths, validation, deterministic behavior when practical, actionable error messages, and bounded memory. Never hard-code a single country, station, or fixed 2025 date range.
6. Make run outputs immutable/uniquely named; record command, resolved config, code revision, dataset metadata/hash or manifest, seed, metrics, and prediction indices. Never overwrite a different context-mode run in the same output directory.
7. Distinguish **train/validation/test** and **all-data retrospective event analysis**. For cause analysis, use all eligible historical station-days if scientifically appropriate; for model error comparisons, restrict to exact held-out test indices and masks.
8. Avoid downloading already cached data. Check licenses/terms and provenance of EEA/Open-Meteo/external fire data.
9. Include unit tests for: time horizon off-by-one; mask and NaN handling; per-country station-index remapping; duplicate station/timestamp handling; rise-bin boundaries; 08:00 baseline availability; onset vs peak detection; all four context modes; prediction alignment; and memory-safe small synthetic runs.
10. If a change touches scientific definitions, document them and ideally provide before/after statistics. Never silently change QC thresholds or evaluation denominators.
11. Do not claim causation based on correlations or heuristic labels. Clearly distinguish **observed**, **inferred**, **hypothesized**, and **unverified**.
12. If requested to implement an entire feature, deliver a complete runnable script or coherent patch, not scattered copy-paste fragments. The user has explicitly asked for complete scripts in previous interactions.
13. Provide exact shell commands to run/test, with virtualenv activation, inputs, outputs and expected artifacts. The user prefers direct actionable commands over generic suggestions.
14. Long-running training or large downloads should not be launched automatically without explicit approval; small smoke tests and dry runs are encouraged.
15. If evidence is missing, say what is missing and inspect code/logs rather than inventing an explanation or experiment result.

## 13. Known unresolved questions and audit checklist

- What are the exact expanded dataset countries/stations and coverage by year? HU was intentionally deprioritized; inspect actual metadata.
- Are EEA hourly series genuinely hourly throughout 2022–2024 or sparse/aggregated in some countries? Validate with observed-value counts, not filename date ranges.
- Are 2022–2026 labels and weather forecasts temporally aligned without look-ahead leakage? What does Previous Runs `fixed_weather_lead_hours=24` actually guarantee for an 08:00 issue?
- Why do some DE samples have future weather missing fraction 0.833333? Is it source availability, column mapping, or data processing?
- Is the expanded val→test gap caused by different seasons, dates, countries, station coverage, data quality or model overfitting?
- What exactly are the 22 expanded static features? Verify context feature names and station metadata.
- Do `calendar` and `all` expanded runs have finished metrics? Do not infer them from earlier run status.
- Is the TCN receptive-field claim of 61 consistent with 48-step inputs and padding/cropping? Check for unwanted look-ahead.
- Are very high measured PM2.5 peaks credible? Check raw EEA validity, PM10, neighbors, instrumentation, and sensor changes.
- How much of rise severity can be forecast from 08:00 meteorology vs only explained retrospectively?
- Are rises dominated by regular evening cycles, regional transport, local emissions, humidity effects, or isolated anomalies? Quantify with actual future covariates and spatial controls.
- How do simple persistence/diurnal baselines compare on **pre-existing high pollution**, where some learned models performed worse?
- Does static context truly help at matched seeds/uncertainty, or is <1% difference noise?
- Are original GRU static artifacts mislabeled/overwritten because of shared output directory?
- Are there selection biases from retained stations, target valid hours, optional pollutant availability, and data coverage across years?

## 14. Recommended immediate Codex first session

Ask Codex:

> Read `AGENTS.md` and inspect the current repository without modifying files. Inventory all data preparation, EEA/Open-Meteo acquisition, modeling, evaluation and event-diagnostic scripts; enumerate CLI arguments and exact input/output schemas; inspect expanded 2022–2026 dataset metadata and all four TCN result directories. Compare actual repository state with this document, flag inaccuracies and missing files, and produce a prioritized plan to build a memory-efficient, provenance-preserving second-stage EEA PM10/NO2/O3 + observed-weather + spatial-coherence event enrichment pipeline. Do not launch full training or network downloads. First propose tests and a small single-country/single-month smoke run.

---

## 15. Interpretation and provenance notes

This document combines **explicit terminal outputs**, **prior discussion of scripts/commands**, and **research recommendations**. Exact numeric tables in §§3–8 are historical user-provided results; recommendations in §§9–14 are plans, not completed experiments. In particular, the raw-AQ cause attribution stage and fire-source verification **have not been shown completed**. The earlier conversation generated scripts, but not all generated files were demonstrated to be present in the user's local repository. Always check. Keep this AGENTS.md updated as verified work progresses, adding dates, commit hashes, dataset manifests and links to run summaries.

## 16. Verified expanded-dataset audit — 2026-10-08

Implemented `audit_pm25_expanded.py`; four synthetic tests in
`tests/test_audit_pm25_expanded.py` pass, including original-observation
persistence, missing values, station misalignment rejection, an end-to-end
small dataset and output overwrite rejection. No training or downloads.

Canonical audit output: `results/europe_2022_2026_audit_20261008_v2/`.
See `report.md`, `audit.json`, six CSV tables and `resource_usage.txt`.
An initial audit directory is retained; all six result tables match exactly.
Run used `.venv_pm25/bin/python`, 37.18 seconds and peak RSS 809,260 KiB
(~790 MiB). Dense NPZ members are streamed into temporary mmap-backed files;
chunked scans release mapped pages on Linux, and temporary files are cleaned.
No git repository was available for recording a revision; input size/mtime
and small-file SHA256 provenance are recorded instead.

Verified split samples: 309,768 / 75,051 / 76,375; station counts:
297 / 298 / 298. `HR0045A` occurs in validation/test but not training.
None/static prediction issue times, station indices, targets and target masks
match dataset test rows exactly. Of 1,808,661 valid test labels,
1,808,096 are shared by both models and persistence. Persistence uses the
last originally observed finite PM2.5 within the 48h history ending at 08 UTC;
34 test station-days have no such observation and 1,002 use an earlier hour
(maximum age 47h). Common-label MAE / RMSE:
- TCN none: 4.016183 / 7.591108.
- TCN static: 3.978172 / 7.519387.
- Persistence: 5.438450 / 9.719987.

True hourly concentration >=25 fractions: train 10.655%, validation 3.805%,
test 11.184%; >=50 fractions: 1.774%, 0.397%, 2.081%. These descriptive
shifts are consistent with a harder test distribution, not proof of the
cause of the validation/test error gap. Valid target maxima by split:
1,017.98 / 434.42 / 969.00 µg/m³, requiring raw-source plausibility checks.

Forecast RH, pressure, precipitation and both wind components are entirely
missing in processed 2022–2023 samples, partially missing in January 2024,
and complete from February 2024 onward. Their aggregate training missingness
is 59.467%, versus 0% in validation/test. Forecast temperature training
missingness is 1.925%. The audit does not establish whether source coverage
or acquisition/column mapping caused this discontinuity. Test historical
O3 original-observation missingness is 79.806%.

At >=25 on shared labels, static precision/recall are 0.7754/0.5771;
persistence 0.5917/0.6113. Static recall on hourly future exceedances with
last-observed baseline <25 is 0.2848. Conditional MAE on true high hours
whose baseline was already >=25 is 12.7517 static versus 11.9625 persistence.
These are retrospective hourly categories, not distinct-episode statistics.

Split issue times are disjoint, but each preceding split's final target ends
at the next split's first issue time. Publication-delay/availability semantics
still need auditing; this observation does not alone prove leakage.

Reproduce in a new directory (existing output directories are rejected):
```bash
source .venv_pm25/bin/activate
python -m unittest discover -s tests -p 'test_audit_pm25_expanded.py'
python audit_pm25_expanded.py --out-dir results/europe_2022_2026_audit_new
```

## 17. Verified offline forecast-weather trace — 2026-10-08

Implemented and ran `trace_pm25_weather_missingness.py`; output:
`results/europe_2022_2026_weather_trace_20261008/report.md` and supporting CSVs,
`trace.json`, `resource_usage.txt`. No training, downloads or dataset changes.
Execution: 62.99 seconds, peak RSS 381,948 KiB (~373 MiB).

Checked all 298 expanded-dataset station forecast Parquets; 1,428 deterministic
station/year sample rows match their forecast cache values and masks exactly.
Checked 32 existing acquisition pickle chunks (four date ranges per country,
all represented stations): zero acquisition-to-cleaned value mismatches.
The five non-temperature forecast features first become finite at exactly
**2024-01-19 12:00 UTC**, across all 298 station caches. They are already
missing in saved 2022 acquisition frames, before dataset sample assembly.

The forecast variable naming, parser and wind-conversion functions in the
on-disk v4/v5/v6 pipelines have identical AST hashes. Synthetic tests confirm
null preservation, populated-feature mapping, UTC timestamps and rejection
of absent column names for each version. Test file:
`tests/test_trace_pm25_weather_missingness.py`.

Conclusion: no observed sample-assembly or cleaned-cache column mapping loss.
A synchronized upstream archive boundary is plausible, but remains an
inference: saved acquisition pickles contain parsed frames, not raw HTTP
JSON, and do not record the historical producing code revision. No cache
repair or backfill is justified by these local checks. Never backfill model
forecast inputs with future measured weather or ERA5.

Next controlled experiment: use a separately named cohort after full-weather
availability, explicitly check all required forecast masks, and compare
forecast-temperature-only versus full-weather inputs on identical dates and
splits. Retain the original expanded benchmark. Weather issuance/availability
semantics and publication delays remain unresolved. Future acquisition should
retain request/schema/coverage provenance, producing revision and raw-response
checksums or raw responses when feasible.

Reproduce (new output directory required):
```bash
source .venv_pm25/bin/activate
python -m unittest discover -s tests -p 'test_trace_pm25_weather_missingness.py'
python trace_pm25_weather_missingness.py --out-dir results/weather_trace_new
```

## 18. Prepared matched weather-input experiment — 2026-10-08

User requested the comparison after the weather trace, then explicitly chose
**prepare and smoke-test for GPU** because CUDA is unavailable in this session.
Full training was not launched. Instructions: `WEATHER_COMPARISON.md`.

Prepared shared immutable cohort:
`datasets_experiments/weather_complete_20261008/processed/`.
Issue dates >=2024-01-20, all 24x6 forecast cells finite and observed;
276,747 samples = 125,321 train + 75,051 validation + 76,375 test.
No completeness exclusions after the selected start date. Original validation
and test date boundaries retained. Test timestamps, station indices, targets
and masks match the original expanded static test predictions exactly.
All 13 original NPZ array names/shapes (with reduced first dimension), feature
order/dtypes and global station mappings preserved. Source row indices,
updated cohort metadata and selection summary saved. Cohort preparation:
88.66 seconds, peak RSS 241,732 KiB (~236 MiB), streaming and temporary mmap.

Added `prepare_pm25_weather_comparison.py`,
`compare_pm25_weather_inputs.py`, `run_pm25_weather_comparison.sh`.
Patched `train_pm25_tcn.py` with backward-compatible default-full
`--forecast-inputs {full,temperature_only}`, optional `--split-file`, and
`--require-cuda`. Temperature-only disables only the five non-temperature
future forecast channels and masks before scaler fitting; historical weather
and AQ remain identical and the architecture has the same parameter count.
Explicit cohort splits override fraction-based splitting; saved counts and
exclusive assignment are checked. Eval-only rejects a differing forecast
ablation when a saved summary is available.

Full GPU launcher uses static context, original 64-channel/4-level/120-epoch
settings, seed 42, sequential separate runs/logs, original early stopping.
It verifies GPU execution and refuses CPU fallback, smoke datasets, and
existing run roots. After training, the comparison validates exact targets,
masks/timestamps/station indices and configs; reports common-label metrics,
hourly thresholds, concentration/horizon/country/month groups and a paired
issue-date bootstrap for MAE(full)-MAE(temperature-only). This is a single-seed
comparison; date intervals do not capture seed variability or long episodes.

Both one-epoch smoke variants completed on 96 rows (32 per split) with
8 channels/2 levels and identical 5,529 parameters. Smoke comparison output:
`results/weather_comparison_20261008_smoke/comparison/`.
These smoke metrics are **not scientific results**. Eight tests passed
(audit, trace and comparison helpers); CUDA guard rejected fallback without
creating outputs. `tests/test_pm25_weather_comparison.py` covers ablation
immutability, value/mask completeness and fixed-split count validation.

Run on the user's GPU environment:
```bash
source .venv_pm25/bin/activate
./run_pm25_weather_comparison.sh
```
Default new run root: `results/weather_comparison_20261008/`;
final report: `comparison/report.md` inside that root.
Original full expanded datasets and result directories were not changed.
Operational forecast availability/publication-delay auditing remains pending.

## 19. Verified completed weather-input comparison — 2026-10-08

User ran the prepared GPU launcher. Read both saved summaries and comparison
outputs in `results/weather_comparison_20261008/`. Both modes completed on CUDA;
best epochs temperature-only 16, full 13; validation MAE 3.084592 / 2.904679.
Original prepared cohort and split remained identical between modes.

Common 1,808,096 hourly labels (76,375 test station-days):
- Temperature-only: MAE 4.412042, RMSE 8.510532, median AE 2.304112,
  bias -1.115686.
- Full forecast weather: MAE 4.135783, RMSE 7.890084, median AE 2.132873,
  bias -1.454960.
- Persistence: MAE 5.438450, RMSE 9.719987, median AE 2.984326,
  bias +0.549482.

Full weather lowers MAE by 0.276259 (~6.26%) and RMSE by ~7.29% versus
forecast-temperature-only. Paired issue-date bootstrap 95% interval for
MAE(full)-MAE(temperature-only): [-0.329867, -0.229104] µg/m³. This is a
single-seed result; date resampling does not capture training-seed variation
or long multi-day episode dependence. Overall signed bias is more negative
with full weather despite lower absolute error; improved MAE does not mean
improved aggregate bias.

At >=25, full versus temperature-only hourly precision 0.7773 / 0.7391,
recall 0.5126 / 0.5047. On future exceedance hours with issue baseline <25,
recall improves 0.2084 -> 0.2471; high-hour MAE 15.3052 -> 14.6396.
Full still misses ~75% of these retrospectively defined crossing hours.
Already-high baseline/true-high hour MAE: full 14.4333 vs persistence 11.9625.
For true values >=50, full MAE 30.8091 vs persistence 27.5451, indicating
remaining conditional failure despite better full-weather global scores.

Original expanded static TCN common-label MAE was 3.978172 (section 16),
lower than the restricted full-weather cohort model's 4.135783 (~3.96% gap).
The evaluation examples are matched; training periods/sample counts differ.
This does not establish a causal benefit of older data or of missing inputs,
but provides no evidence that discarding older incomplete-weather history
improves the benchmark. Retain original expanded static model as the current
best evaluated static TCN of these experiments. Extra forecast variables
help within the restricted cohort; availability defects remain worth auditing,
and event enrichment is still needed to investigate rise mechanisms.

## 20. Verified retrospective enrichment pilot — 2026-10-09

Implemented `enrich_pm25_events.py` and ran the offline PL / January 2026
pilot. Canonical outputs: `results/event_enrichment_PL_202601_20261009_v2/`.
Initial pilot outputs are also retained. No training, network calls, downloads,
source dataset changes, or attribution claims. Report: `report.md`.
Runtime 33.70 seconds; peak RSS 411,744 KiB (~402 MiB).

Inputs: existing source `events.csv`; country AQ/ERA5/forecast manifests;
local cleaned country AQ Parquet (Arrow batch-filtered to the month/window);
per-station ERA5 and Previous Runs Parquets; combined station coordinates;
saved QC-removal flag CSV. Wind-unit metadata is not retained by acquisition,
so enriched wind values are explicitly in unknown cache units and no physical
low-wind threshold is used. Historical parser/request code does not specify
wind units or retain hourly_units; do not assume m/s from the column names.
Raw validity/units/instrument flags are not recoverable from cleaned caches;
QC provenance is inherited, not independently certified.

50 stations, 1,541 source-usable station-days, 1,077 rises. The prepared
country dataset has 1,547 January samples; six absent from source events are
listed in `days_absent_from_source_events.csv`. Cause attribution is unknown
for every record. Original event thresholds and 06:00–08:00 median PM2.5
baseline are preserved and checked against cached observations. Exact issue,
onset, peak, 24h end and threshold-run end measurements are added separately.
Run ends touching the horizon or a missing hour are right-censored; missing
hours break duration runs.

Outputs: `enriched_station_days.csv`, `trajectories.parquet` (49 hours from
issue-24h through issue+24h, pollutants + retrospectively observed ERA5 +
separate fixed-lead forecast fields), `neighbor_pairs.csv`,
`matched_controls.csv`, `control_associations.csv`, `severity_summary.csv`,
`metadata.json`, six plots selected near each severity bin's median rise,
and execution/profile notes. ERA5 is reanalysis, not station-measured weather.
Legacy forecast-derived source fields are renamed with legacy_forecast prefixes.
Original static TCN event-error fields remain linked to the source event rows.

Neighbor sensitivity: 25/50/100 km, same-country stations only, neighbor
maximum within +/-2 hours of local PM2.5 peak versus neighbor three-hour issue
baseline; >=3 µg/m³ and >=25% neighbor rise. Correlations require >=12 paired
hours and nonconstant series. 691 rises have a usable 50 km neighbor; spatial
fractions are conditional on availability and are not all-event prevalence.
Missing neighbors remain unknown. Sparse neighborhoods are not plume tracks.

Matched 443 rises to same-station/month non-event days with replacement;
issue median PM2.5 +/-5, issue ERA5 RH +/-10, temperature +/-5. Changes use
the same horizon as the event peak for both days. Valid pairs differ by
pollutant: PM10 388, NO2 293, O3 189. Median paired event-minus-control change:
PM10 +28.25, NO2 +7.80, O3 -14.20 µg/m³; RH +3 percentage points;
temperature +0.40 °C. These are descriptive selected associations with no
causal estimates/uncertainty intervals. Matching on future non-event status
is retrospective, and station-days/pairs are not independent.

Across rise bins 3–5, 5–10, 10–15, 15–25, 25–40, 40+, counts:
43 / 162 / 173 / 213 / 191 / 295. Median observed PM10 issue-to-PM2.5-peak
change: 4.60 / 8.10 / 13.00 / 20.85 / 35.50 / 63.60 µg/m³. Median NO2
change: 1.70 / 2.00 / 3.20 / 4.40 / 7.80 / 8.80. Median ERA5 RH change:
-2 / -2 / 0 / 0 / 0 / +2 percentage points. Missing PM10/NO2/O3 at peak
among rises: 105 / 265 / 591. Larger particulate co-rises and spatial
support are observed; sources remain unproven and humidity effects are not
ruled out by small median RH changes. This is one winter month/country.

Four tests in `tests/test_enrich_pm25_events.py` pass: ratio denominator and
NaNs, correlation overlap/variance, geographical distance, gap-broken run
length, UTC windows and duplicate-hour rejection. Output validation checked
source baseline/peak agreement, every trajectory length, all 443 control
calipers/non-event membership, unknown cause labels and six plot files.
One plot was inspected visually.

Reproduce in a new output directory:
```bash
source .venv_pm25/bin/activate
python -m unittest discover -s tests -p 'test_enrich_pm25_events.py'
python enrich_pm25_events.py --country PL --month 2026-01 \
  --out-dir results/event_enrichment_PL_202601_new
```
The script also accepts other countries/months and radius/window/control
calipers. Full European seasonal replication, instrument/raw QC audits,
station-specific seasonal anomaly measures and independent fire attribution
are still future work; no retrospective fields were added to training inputs.

## 21. Verified six-case seasonal enrichment replication — 2026-10-09

Implemented `replicate_pm25_event_enrichment.py`,
`pm25_replication_uncertainty.py`, `plot_pm25_event_replication.py` and
`EVENT_REPLICATION.md`. Ran PL/DE/CZ January and July 2025 sequentially,
using existing `enrich_pm25_events.py` and local caches only. No training or
downloads. Original PL/January-2026 pilot/model/dataset artifacts preserved.

Canonical report: `results/event_replication_202501_202507_20261009_v2/report.md`.
Six immutable case outputs/logs are under
`results/event_replication_202501_202507_20261009/cases/` and its parent.
Initial run: 7:03.19, peak RSS 556,076 KiB (~543 MiB). Refined
summary/inference run reused cases: 1:14.09, 543,968 KiB (~531 MiB).

Case source-usable days / rises / control matches:
- PL January: 1,550 / 1,166 / 634; July: 1,538 / 859 / 705.
- DE January: 3,097 / 1,926 / 1,549; July: 3,100 / 1,051 / 983.
- CZ January: 916 / 795 / 214; July: 923 / 757 / 237.
Total 11,124 days, 6,554 rises, 4,322 matched rises, 180 unique stations.
Prepared-country samples absent from source events by case: PL Jan/Jul 0/6,
DE 3/0, CZ 14/7. Do not treat these selected rises as unique episodes.

Replication spatial classification is stricter than the pilot summary:
>=2 same-country neighbors, each with >=12 paired observed future hours,
finite baseline/near-peak changes. Shared majority >=50% of usable neighbors
have >=3 µg/m³ and >=25% rise within +/-2h of the local peak; partial support
is >0 but <50%; no_neighbor_rise is exactly zero support with adequate
neighbors, not proof of an isolated source. Insufficient neighborhoods stay
unknown. Radii 25/50/100 km. At 50 km, shared-majority fractions of **all rises**:
CZ Jan/Jul 0.591/0.524, DE 0.574/0.426, PL 0.360/0.270.
Unknown fractions: CZ 0.287/0.259, DE 0.242/0.269, PL 0.570/0.587.
No-neighbor-rise fractions: CZ 0.034/0.067, DE 0.062/0.146,
PL 0.034/0.058. Sparse/selected stations and borders limit interpretation.

All six matched PM10 mean event-minus-control changes are positive with
95% intervals excluding zero. Means (Jan/Jul): PL 25.50/12.30,
DE 13.88/12.42, CZ 19.20/12.28 µg/m³. NO2, O3 and RH evidence varies by
country/month; DE has zero O3 pairs, not zero ozone. Causes remain unknown.
Seasonal PM10 mean-change contrast (July minus January) is -13.20 in PL,
95% CI [-21.70,-6.24]; DE/CZ contrasts have intervals spanning zero.
DE NO2 contrast -8.68, CI [-15.93,-1.41]. These are two-month, selected
association contrasts, not annual seasonality estimates or attribution.

Uncertainty: 500 crossed station/3-day UTC-block bootstrap replicates,
feature-specific available cases. Matched pairs share station and event/control
block weights; shared blocks count once. Seasonal contrasts share station
weights across months, with month-specific block draws. Fixed matching;
no rematching. Omit intervals with <5 stations or <5 blocks or insufficient
usable resamples. This approximate method does not remove confounding,
represent model-seed variability, or fully capture long episodes.

TCN predictions reconstructed using the trusted original expanded static
checkpoint, saved scalers, unchanged architecture, CPU inference only.
**January 2025 is training; July 2025 is validation, used for early stopping.**
These are diagnostic reconstructions, not held-out results. Root diagnostic
files carry model_split on every row; errors by severity/spatial group and
joint severity × spatial strata are separate tables. Peak-underprediction
and >=10 underprediction fractions have uncertainty estimates when supported.
The two inference runs produced exactly identical predictions.

Outputs include coverage, observed changes, spatial summaries, matched and
seasonal associations, diagnostic predictions/errors, jointly stratified
model errors, enriched rises with split/spatial labels, matched dates,
provenance, resource usage, report and two inspected summary figures.
Five tests passed in `tests/test_replicate_pm25_event_enrichment.py` and
`tests/test_pm25_replication_uncertainty.py`. Output verification covered
counts/unique rows, category denominators, unknown causes, split labels,
interval ordering and prediction reproducibility.

Reproduce (new output directory):
```bash
source .venv_pm25/bin/activate
python replicate_pm25_event_enrichment.py --out-dir results/event_replication_new
```
Reuse completed immutable cases for a new summary:
```bash
python replicate_pm25_event_enrichment.py \
  --reuse-case-root results/event_replication_202501_202507_20261009/cases \
  --out-dir results/event_replication_summary_new
```
For independent model-error evaluation of the same month pair, January/July
2026 lie in the current held-out test window; that replication has not been
run here. Event sources, raw/instrument QC and fire evidence remain unresolved.

## 22. Verified held-out event replication — 2026-10-09

Completed PL/DE/CZ January/July **2026** (six test cases) at
`results/event_replication_heldout_202601_202607_20261009/`.
Report: `report.md`; reproduce instructions in `EVENT_REPLICATION.md`.
Saved-test mode added to `replicate_pm25_event_enrichment.py`, with strict
alignment/metrics in `evaluate_pm25_saved_test.py` and figures in
`plot_pm25_heldout.py`. No training, checkpoint inference or downloads.
Existing PL/January-2026 pilot reused unchanged; five cases enriched locally.

11,067 usable station-days, 6,770 rises, 180 distinct stations, 4,064 matched
controls; 67 prepared days absent from source usable-events table excluded.
All 76,375 saved original expanded-static test examples verified against dataset
NPZ/CSV times, global station mapping, targets and masks before subset selection.
262,343 common target hours, no missing persistence baselines. Persistence is
last originally observed finite PM2.5 at/before issue, ignoring interpolations;
95 days have baseline age 1–2h. Event extraction retains its separate 06–08
observed-median baseline. All selected model errors explicitly marked test.

TCN/persistence hourly MAE (µg/m³):
- CZ January: 11.4494 / 13.4716; July: 3.4945 / 5.5081.
- DE January: 5.2763 / 6.1093; July: 2.0095 / 2.4429.
- PL January: 11.5438 / 13.9430; July: 2.1472 / 2.8029.

TCN point MAE is lower in six cases, but crossed station/3-day-block 95%
intervals for paired station-day MAE differences include zero in CZ/January
and DE/January; clear improvement in the other four. These are day-weighted
comparisons, distinct from global valid-hour weighting. 500 replicates,
minimum five stations/blocks, approximate temporal/spatial dependence as §21.
Among future-observed shared-majority rises at 50km, clear paired MAE benefit
only in PL/January and CZ/July. No generic claim that regional rises are
forecastable or that lack of neighbor rise proves an isolated source.

**July >=25 hourly recall is CZ 3.14% (15/477), DE 0% (0/220), PL 0.8% (1/125).**
Persistence recall is higher but has more false alarms. Summer low global MAE
conceals elevated-hour misses. Threshold metrics are point estimates without
uncertainty intervals. This selected enrichment subset is not the full test set.

Outputs include common aligned predictions/masks/baselines/age, per-day errors,
all-case threshold confusion counts, TCN/persistence scores by severity and
spatial support jointly, paired uncertainty, observed pollutant changes,
matched associations and seasonal contrasts, spatial sensitivity, provenance,
report and inspected figures. Germany O3 remains missing; source/instrument QC
is inherited from cleaned caches; attribution stays unknown. Future neighbor
and measured pollutant evidence remains retrospective, never model input here.

7:22 elapsed, peak RSS 586,824 KiB (~573 MiB). Eight unittest tests passed;
output checks verified unique held-out rows, counts, masks, exact error sums,
threshold counts, spatial denominators and interval ordering. Existing outputs
preserved. The earlier §21 note that the 2026 replication was not run is now
superseded. A future neighbor-input experiment must use only observations
available at/before 08 UTC and require a separately authorized training run.

## 23. Verified pre-issue precursor diagnostic — 2026-10-09

Implemented/run `diagnose_pm25_precursors.py`; reproduction and limitations:
`PREISSUE_PRECURSORS.md`. Canonical outputs:
`results/preissue_precursors_20261009_v2/report.md` and CSVs/figure.
12 PL/DE/CZ January/July2025 and2026 cases; 22,191 station-days, 13,324 rises,
10,795 matched event/control pairs, 180 stations. January2025 train and
July2025 validation processed first; unchanged definitions applied to2026
confirmation. The2026 outcomes were previously inspected, so do not describe
this as a pristine untouched test or future fitted-model generalization.
No fitting/model inference/training/downloads. Inputs and earlier outputs read
only. Initial failed output folder preserved; v2 is the completed run.

Definitions saved before extraction. AQ: 3-hour medians ending-lag minus the
3-hour median ending-lag-6; >=2 original finite observations in each window.
Lags0/1/3h, neighbors25/50/100km, >=2 usable same-country neighbors from the
combined station selection. Reads raw cleaned AQ month-by-month in Arrow
batches, including neighbor days missing usable source events. Neighborhood
mean change and fraction rising >=3 and>=25% of earlier median (floor1).
Forecast features: fixed mean leads19–24 minus1–6, >=4 finite each; precipitation
sum only with24/24. No future measured pollution, ERA5, observed peak timing,
or retrospective neighborhood labels enter features/matching. Reporting and
forecast release/delivery timestamps are absent: observation-cutoff delay
sensitivity does not certify real-time availability. Forecast timing remains
provisional fixed-lead metadata; raw/source QC inherited, wind units uncertain.

Controls rematched without ERA5: same station/month, nearest lag1 PM2.5 recent
median within±5, earliest date tie, replacement. Regression-to-the-mean and
selection/confounding remain; this does not prove incremental information
beyond full local history. 500 crossed station/3-day-block matched intervals,
fixed matching, >=5 stations and blocks, unadjusted multiple comparisons.

Both primary lag1/50km neighbor mean-change and rising-fraction matched
intervals include zero in **all12 cases**; local PM2.5 morning-change intervals
also span zero throughout. Fixed neighbor-majority warning catches4.8–18.8%
of2026 rises among available days, false-alarm rates5.0–23.0%. Signal coverage
PL41.6–42.1%, CZ67.7–72.3%, DE76.5–76.9%; missing neighborhoods remain unknown.
On identical available local/neighbor days, neighbor precision divided by
rise prevalence is0.52–1.07. High precision can reflect high event prevalence.
These are station-day rises, not hourly concentration exceedances. Point rule
metrics have no confidence intervals. Full severity/delay/distance sensitivity
is exported, with common-cohort comparisons separate from all-available rates.

An isolated primary forecast-RH association: PL/January2026 event-minus-control
+3.89pp, unadjusted approximate95%CI[+0.75,+6.83]; not replicated evidence across
development/countries. Do not choose a feature solely from inspected test.
No consistent early neighborhood warning under these definitions; no evidence
yet to justify neighbor-input training. This does not imply inherent
unpredictability or exclude other windows/transport mechanisms. Future studies
must establish incremental development-data value and real-time availability.

Outputs: frozen definitions, per-case features/counts/splits, distributions and
missingness, matched pairs, associations by six rise bins, warning confusion
counts/precision/recall/false alarms for rise>=3/5/10/15/25/40, common-cohort
prevalence/lift, provenance, report and inspected primary figure. Main run3:34,
peak RSS595,812KiB (~582MiB), short additional common-cohort postprocessing.
11 tests passed (6 precursor,3 replication,2 uncertainty); checks verified
unique rows, counts, station/month matching, feature missingness, warning/common
cohort denominators, bootstrap support and interval ordering. Future AQ
perturbation and observation-delay exclusion explicitly tested.

## 24. Verified training-objective audit — 2026-10-09

Implemented/run `audit_pm25_training_objective.py`; instructions:
`TRAINING_OBJECTIVE_AUDIT.md`. Canonical:
`results/training_objective_audit_20261009_v2/report.md`.
Original expanded461,194 samples and completed none/static runs only. No model
execution, checkpoint loading, training or downloads; prior files preserved.
Temporary streamed mmap labels, chunk4096. Exact full saved-test alignment.

Valid hourly labels: train7,136,523; validation1,772,522; test1,808,661.
≥25 counts/shares: train760,382/10.65%; val67,450/3.81%; test202,286/11.18%.
≥50: train126,597/1.77%; val7,029/0.40%; test37,646/2.08%.
Training contains many elevated observations. Validation issue window
April8–December18,2025 excludes January–March and has a materially lighter tail.
Do not attribute the whole shift to season alone: station/year effects coexist.
Binary target masks verified; minimum valid target hours per sample is1.
Coverage by split, country and issue-month and disjoint bands exported.

Current training code and saved configs: unweighted masked Huber δ1 in raw
PM2.5 units; mean over finite valid labels within each batch. Same derivative
magnitude for errors10 and100µg/m³ before batch normalization. Uniform sample
shuffle, no severity/onset weighting or auxiliary loss. Epoch train_loss is
mean batch means; actual epoch label weights vary with valid batch denominators.
Global validation MAE controls saved checkpoints (improvement>1e-4, patience15)
and ReduceLROnPlateau (patience5, factor.5); global gradient clipping1 and AdamW.

Static saved-test≥50 hours contribute15.91% Huber loss,2.39% summed output-
gradient magnitude, versus2.08% of labels. They are penalized, not ignored.
Decomposition is retrospective test output derivatives, not actual training
or parameter gradients; shared parameters, Jacobians, cancellation, clipping
and optimizer updates prevent equating this with training influence.

Exact selection reconstruction: none best31/stopped46; static best21/stopped36.
Minimum validation RMSE at35/23, with small improvements. No epoch-level
threshold/peak metrics or full validation prediction files are available.
Cannot establish whether a different epoch would improve elevated-hour recall
or that loss/early stopping caused misses. Weights/selection changes remain
experimental hypotheses, not measured improvements.

Full-test static≥25 recall57.72%; all-country July2026 recall11.46%
(155/1,353 true hours). Earlier selected PL/DE/CZ July cases0–3.1% have a different
denominator. Do not describe model-wide recall as near zero. Test ≥25 MAE13.18,
bias−10.74; ≥50 MAE27.44, bias−26.39. Reports include both none/static full-test
loss/error/gradient contributions, confusion counts, and monthly/country metrics.

Four tests passed including actual masked-loss gradient agreement, mask/count
semantics and early-stop tolerance/patience. Checks verified split/group sums,
binary masks, concentration/loss/gradient partitions, threshold confusion counts,
selection reconstruction and unchanged input size/mtime manifests. Figure
inspected.8.00s, peak RSS330,284KiB (~323MiB); both audit outputs retained,v2canonical.
A future controlled objective comparison should retain an unchanged baseline,
include winter/summer development validation, log tail errors/precision/recall/
false alarms by epoch and freeze development choices before confirmation.
No tuning on inspected2026 test; no new experiment launched here.

## 25. Prepared controlled objective experiment —2026-10-10

User authorized preparation, protocol, winter/summer split, per-epoch evaluation
and GPU launcher with smoke checks. **No full training or downloads launched.**
Canonical preparation:`results/objective_experiment_prepared_20261010/`;
review/reproduction:`OBJECTIVE_EXPERIMENT.md`. Training launch remains separate.

New chronological split:training2022-01-01 through2024-12-31 (281,050 samples);
validation2025-01-01 through2025-12-18 (103,769); unchanged confirmation dates
2025-12-19 through2026-09-01 (76,375). Development covers all four seasons,
December partial. No target-hour overlap at split boundaries; historical input
overlap is legitimate. Train-only scalers must be refitted. Both arms retrain
on identical new cohorts; old best checkpoints are not matched controls.
Train valid labels6,454,359,≥25=588,754/9.12%; validation2,454,686,
≥25=239,078/9.74%. Only development labels summarized during preparation.

Baseline staticTCN Huberδ1; weighted arm target≥25 weight2, otherwise1,
normalized asΣwHuber/Σw over valid labels. Same full forecast inputs, architecture
64channels/4levels/kernel3/dropout.15, batch128, optimizer and seed42. Unchanged
global-MAE checkpoint selection/LR schedule isolates loss change. No target
weighting in inference features or diagnostic metrics. Defaults preserve old
loss behavior. `train_pm25_tcn.py` adds elevated loss arguments, optional
per-epoch validation diagnostics, selected-validation predictions, development-
only return before test inference, and explicit fresh-output rejection.

`pm25_objective_metrics.py`:all/season/rise/nonrise scores; thresholds15/25/35/50
conditional errors/bias, confusion counts/precision/recall/false alarms,
post-issue high-hour recall, peak errors/≥10 underprediction. Issue baseline is
last originally observed finite historyPM25, age saved. Retrospective rises
use peak−baseline≥max(3,.25max(baseline,1)), separate from old06–08 median source
events. Unknown baseline cases excluded from rise strata, missing counts retained;
no future measurements become features. Seasons follow issue month inUTC.

Frozen screening gates:pooled validation≥25 MAE improves≥10%; pooled≥25 recall
increases≥5pp; global MAE worsens≤5%; non-event-hour false-alarm rate increases
≤1pp; winter/summer≥25 recall each does not decline. These are proposed
engineering tolerances, not optimal scientific constants. No search or test
selection. Single paired seed exploratory; favorable results need another
predeclared paired seed and uncertainty analysis. Inspected2026 test not pristine;
confirmation requires frozen development choices and separate authorization.
Operational ERA5/reporting/forecast availability remains unresolved.

Files:`prepare_pm25_objective_experiment.py`,
`compare_pm25_objective_experiment.py`, `run_pm25_objective_experiment.sh`.
Launcher defaults to--check;--run explicitly starts sequentialGPU arms, requires
actual CUDA matrix operation, refusesCPU fallback/existing outputs, validates
frozen input/code manifests, and uses--development-only. Comparator checks
source validation time/station/targets/masks exactly, objective/seed/inputs,
identical training configs except output/weight, identical scalers, then scores
predeclared gates. Never reads test predictions. No run root created here.

12 tests passed:5 objective,4 audit regression,2 trainer-boundary integration,
1 full comparison/corruption test. Full-architecture real16-sample train/val
CPU forward, losses and diagnostics passed with0 optimizer steps; no real test
rows selected. Eval-only development path tested using locally-created untrained
fixture checkpoint plus synthetic masked confirmation row:exactly1 validation
prediction, no optimizer/test prediction/history. Launcher readiness, forced-
no-CUDA and existing-output guards verified. CUDA unavailable here; actual full
GPU runs untested. Preparation2:07, peakRSS481,252KiB (~470MiB). Prior dataset,
model results and audits preserved. Protocol finalized before any training.

Review/check:
```bash
bash run_pm25_objective_experiment.sh --check
```
Explicit future GPU execution:
```bash
bash run_pm25_objective_experiment.sh --run \
  results/objective_experiment_prepared_20261010 \
  results/objective_experiment_runs_20261010
```

## 26. Verified user-completed objective experiment —2026-10-10

User supplied successful GPU logs; local artifacts inspected at
`results/objective_experiment_runs_20261010/`. Both arms completed33 epochs,
selected18 by unchanged global validation MAE. Dataset split identical;
103,769 validation samples,2,454,686 valid labels. Summaries explicitly
`test_evaluated=false`, `test=null`. Comparator already performed exact source
validation alignment, objective/seed/config/scaler controls. No further training,
downloads or test evaluation launched by Codex while interpreting the result.

Baseline/weighted validation:
- globalMAE3.8067/3.8605 (weighted cost1.42%);
- true≥25 MAE12.8275/11.9145 (gain7.12%);
- ≥25 recall57.66%/64.90% (+7.25pp);
- ≥25 precision75.24%/68.99%;
- ≥25 non-event-hour false-alarm rate2.05%/3.15% (+1.100pp);
- ≥25 post-issue high-hour recall26.83%/38.36%;
- summer≥25 recall10.22%/13.73%;
- winter≥25 recall68.38%/75.00%, false-alarm rate7.67%/11.43%.

**Frozen screen fails two gates:**high25 MAE gain7.12%<10%; false-alarm increase
1.100pp>1pp. GlobalMAE, pooled recall gain, winter/summer recall gates pass.
Do not loosen criteria after seeing the outcome or report this as a successful
weighted candidate. Loss weighting changes the detection/error tradeoff in
one paired seed; reproducibility unknown. Summer still misses~86% of true high
hours. No claim that weighting solves atmospheric forecastability or explains
causes. No alternative checkpoint selection from newly inspected epoch metrics.

Added `comparison/interpretation.md` alongside preserved original outputs.
Next useful analysis:paired newly raised false alarms/rescued high hours on
saved validation by season,country,horizon,true concentration and issue baseline;
distinguish post-issue rises from already-high/declining pollution. Do not launch
a weight search, another full run or test evaluation from the failed screen.
Future experiment design should follow diagnosis rather than relaxing gates.

User logs:PyTorch2.5.1+cu118/MX350(sm61), actualCUDA matrix probe passed;
baseline3:23:20, peakRSS3,618,868KiB; weighted2:03:32, peakRSS3,577,116KiB;
both exit0. Runtime difference alone does not imply weighting is faster.

## 27. Verified paired prediction-change audit —2026-10-14

User authorized examination of saved objective experiment validation predictions.
Implemented/run `audit_pm25_prediction_changes.py`; added timing follow-up
`summarize_pm25_alarm_timing.py`. Canonical:
`results/objective_prediction_changes_20261014/report.md`;
reproduction:`PREDICTION_CHANGE_AUDIT.md`. Original prediction/protocol/result
files preserved. No training, model inference, downloads or test evaluation.

Exact alignment checked for103,769 validation station-days,2,454,686 valid hours:
source targets/masks/times/globalstation indices, CSV station mapping, matching
arms/scalers/configs. Independently reconstructed issuePM25 and observation age
using original history masks, excluding interpolation. Changed primary25-hour
keys unique (64,999); all eight transitions partition every valid hour at
15/25/35/50. Breakdowns by country, season, country×season,24leads, true-value
bands, issue status/age and change from issue; denominators/counts reconciled.

At≥25:rescued23,399, lost6,077, newfalse29,946, removedfalse5,577 hours.
Net:+17,322 correctly detected high hours; +24,369 false alarms. Counts are
hourly observations, not independent episodes/alerts.60.4% of rescued hours
(14,127) follow issuePM25<25;9,246 already-high and26unknown. This is not all
persistence, but rescue of later high hours does not establish onset prediction.

Fresh issue plus complete prefix through first high:15,668 station-days;
recall at first observed high rises9.22%→17.05%. Summer1,509 such days:
2.05%→2.92%. All predictions issued08UTC; earlier predicted target crossings
are timing forecasts, not earlier-issued warnings. Timing-error medians condition
on a predicted crossing and must not obscure many days with no predicted high.

New false alarms:10,385/34.7% issuealready≥25;19,534 issuebelow25;27unknown.
Median actual17.85, baselinepred22.18, weightedpred26.93.64.5% occur below20,
so not mostly tiny threshold errors. Hourly timing relative to observed high
within the forecast horizon:afterlast10,713/35.8%; between8,050/26.9%;
beforefirst4,142/13.8%; noobservedhigh7,041/23.5%. Fresh issue and full24-hour
observation cohort27,576 new false alarms has nearly identical proportions.
Missing/out-of-window highs can obscure boundaries; separated observed high
hours are not necessarily one physical episode. Earlier false-alarm hours remain
false alarms under the frozen hourly criterion even if a later high occurs.

Winter contributes18,082/60.4% of allnew false alarms. Winter false-alarm rate
netincrease3.76pp. Country point effects differ:DE recall−1.19pp/FAR+0.052pp;
other countries recall improves with morefalse alarms. Do not interpret these
as causal geography effects. Both model trajectories changed after training;
weighting is consistent with broadened/high forecasts around pollution periods,
not proven to encode a particular persistence/decay mechanism or cause.

500 crossed station/3-day UTC-block bootstrap, min5support stations/blocks:
pooled recallΔ+7.25pp95%CI[+5.56,+9.11]; FARΔ+1.10pp[+0.82,+1.41]. Approximate,
unadjusted, conditional on one paired seed; no training-seed variability. The
1pp budget falls within FARinterval; frozenpoint-estimate gate still fails.
No relaxing gates/checkpoint picking/weight search or test scoring. Potential
next development-only question:discrimination at matchedFAR versus mostly an
upward forecast shift, separately from the failed frozen experiment.

Artifacts:all-transition tables, primary changed hours, stationday counts,
changed-hour details, onset timing/strict-cohort summaries, netchanges by group,
paired uncertainty, timing decomposition and sensitivity, metadata/provenance,
report and four illustrative panels (chosennear75th percentile changed-hour
counts; not representative independent episodes). Four unit tests passed;
all partition/count/denominator/CI support and input-preservation checks passed.
Plots inspected. Main1:40, peakRSS416,368KiB (~407MiB), shorttiming followup.

## 28. Verified validation discrimination audit —2026-10-15

User authorized matched false-alarm/precision–recall comparison with persistence.
Implemented/run `audit_pm25_discrimination.py`; instructions
`DISCRIMINATION_AUDIT.md`. Canonical
`results/objective_discrimination_20261015/report.md`. No fitting, training,
model inference, downloads or test evaluation. Original outputs and failed
frozen screening gates unchanged; this is a separate descriptive diagnostic.

Truth≥25, continuous concentration scores (not probabilities). Overall and
UTC issue-month seasons. Identical common labels across baseline/weighted/
persistence:2,452,608 hours,238,999 high,103,649 usable days. Original full
validation2,454,686 hours:2,078 hours/120 days excluded for missing persistence.
1,412 total validation days have a stale finite baseline (retained with age).
Rechecked source y/mask/time/station alignment; reused independent Oct14 source-
history-mask issue-baseline certification only after every certified input was
verified unchanged. No future test predictions read.

Exact tied-score curves; no random tie splitting/interpolation. Six fixed
FPR ceilings0.1/0.5/1/2/5/10%, plus each cohort's empirical baseline native25
FPcount ceiling. Choose maximum attainable recall at/below that integer ceiling;
report achieved FPR and cutoff. Persistence can leave unused budget due to ties.
These cohort-selected cutoffs are retrospective/optimistic, not deployed
thresholds or changes to the physical true≥25 target. Validation already used
for checkpoint selection; no pristine generalization claim.

At pooled baseline-native ceiling2.049%:recall baseline57.67%,weighted55.82%,
persistence38.92%. At fixed2%:57.23/55.33/38.51%. Weighted loses at all pooled
0.1–2% ceilings; essentially ties5%, gains0.63pp at10%. Weighted diagnostic
cutoff27.41 at baseline ceiling versus baseline~25; native25 recall gains do
not imply better low-FPR identification. Do not adopt this cutoff operationally.

Winter-native ceiling7.675%:baseline68.39%,weighted65.91%,persistence54.06%.
Weighted worse at every examined winter ceiling. Spring/autumn mixed by budget.
Summer point gains across examined ceilings; AP.2210→.2402, native-ceiling
recall10.27→11.84% (persistence5.44%). Conditional summer recall CI spans zero.
Both TCNs beat persistence at all examined matched budgets/cohorts.
Overall AP.7308→.7240, AUC.9477→.9485; winter AP.8018→.7909.
AP depends on prevalence (winter26.8%,summer0.9%); compare models within cohort.
AUC alone conceals low-FPR and seasonal tradeoffs. Not a uniform score offset:
57.0% of common forecasts raised, median+.166µg/m³, ranking changes unevenly.
Retain baseline reference; no support for stronger global weighting/full rerun.

500 crossed station/3-day block bootstrap draws at FIXED full-cohort selected
cutoffs give conditional recall/FPR contrasts. At native pooled ceiling,
weighted−baseline recall−1.85pp CI[−3.43,−0.14]. Cutoffs not reselected and FPRs
not held matched within draws. These are NOT CIs for optimal matched-budget
maxima, ROC AUC/AP, seed variability or test performance. Do not overstate.

Artifacts:common coverage, ROC AUC/noninterpolatedAP/native25 confusion counts,
105 exact matched-budget operating points/cutoffs, recall differences, score
shifts, conditional paired intervals, full compressed tied-score curve counts,
inspected ROC/PR figures (plotting only thinned), frozen diagnostic definition,
provenance and report. Five unit tests passed (hand-calculated tied AUC/AP,
no tie splitting, additive-shift invariance, score/FP ceiling validation,
paired bootstrap identity). Output checks verified all curve counts/endpoints/
order/AP/AUC,105 actual TP/FP budget points, source/cohort sums, CI ordering,
input preservation and unchanged failed screen.21.17s, peakRSS477,584KiB (~466MiB),
short plot-margin refinement. Future direction:separate calibrated exceedance
warnings from concentration point forecasts with chronological development
calibration/evaluation separation; no probability fit or new training done here.


## 29. Local Git initialization and ordered milestone capture —2026-10-16

User requested Git initialization and commits in research order. Initialized
local branch main; no remote configured or publication/push. GIT_HISTORY.md
explains the honest reconstruction:milestones follow recorded sections16–28,
with current surviving source snapshots, cumulative actual AGENTS prefixes and
actual commit timestamps. Exact prior file revisions were never saved and are
not invented. Existing trainer already includes later flags in foundation.

All root source/requirements/launchers, tests, run guides and curated small
reports/figures/metrics/dataset/run metadata captured. RESEARCH_ARTIFACTS.json
records selected source/evidence paths, sizes and SHA256. Large datasets,
caches, tensors, checkpoints, per-example outputs, environments and credential
folders remain on disk and ignored; Git is not their backup. No source/model
result or frozen protocol rewritten; no training, inference or downloads.
README.md documents scope, research status and reproduction references.

## 30. Ongoing Git workflow and future website —2026-10-16

User preference:from now on, keep committing when needed. Commit completed,
reviewable logical changes after relevant checks; do not wait for another commit
request. Use descriptive messages and report the commit plus validation. Avoid
committing unrelated user edits. Keep credentials and bulky generated artifacts
ignored, preserve existing scientific results and frozen protocols, and do not
push/publish without authorization. This preference does not authorize new full
training, downloads, changing scientific acceptance gates or test-set tuning.
Future commits record actual current edits, unlike the initial15-commit
milestone reconstruction.

The user anticipates a small website later; no site build, stack, hosting or
publication is requested yet. Keep outputs suitable for a lightweight read-only
historical forecast/results demo before claiming live operational forecasts.
Current scientific reference remains unweighted staticTCN. Next research direction
is a separately specified development-only exceedance-probability calibration
study with chronological calibration/evaluation separation; no fitting launched
by recording this preference. Real-time input availability and operational
forecasting remain unresolved and must be explicit in a future site.

## 31. Prepared probability calibration protocol and historical web export —2026-10-16

User authorized preparation of calibration protocol and website export together.
Implemented/run`prepare_pm25_probability_demo.py`; human guide
`PROBABILITY_CALIBRATION.md`. Prepared outputs:
`results/probability_calibration_prepared_20261016/`. No probability fit, newTCN
training, model inference, downloads or test evaluation. Unweighted staticTCN
reference and failed weighted-screen gates unchanged. Future website remains
unbuilt/unpublished; no frontend stack or hosting chosen.

Fixed chronological2025 issue blocks:calibrationJan1–Jun30(53,556 days,
1,270,285 valid hours,179,151≥25); policyJul1–Sep30(27,129 days,640,820 valid,
5,097≥25); development evaluationOct1–Dec18(23,084 days,543,581 valid,54,830≥25).
No overlapping target hours. All103,769 saved validation rows assigned once;
source targets/masks/times/globalstation mapping exactly checked. Row assignment
CSV stays local/ignored. Compact protocol,coverage/provenance/report versioned.

**Exploratory only:**all blocks already influenced original checkpoint selection
and previous diagnostics. Chronological calibrator/policy separation cannot
undo base-model selection or make this untouched evaluation. Evaluation lacks
spring/summer; summer policy labels are not independent evaluation. Inspected
2026 test not pristine and not read. Need genuinely excluded future evidence or
new base-model selection protocol for clean confirmation.

Proposed single candidate (not fitted):score-only logistic sigmoid on
predictedPM25/25,intercept,L2C1,lbfgs,max_iter1000,no class weights/oversampling;
calibration block only, require positive score coefficient. Positive scalar
sigmoid preserves ranking, cannot improveROC/AP; purpose is honest probability
reliability/separate alert policy. Constant reference is frozen calibration
prevalence, not evaluation prevalence. Policy selects maxrecall deterministic
cutoff under1%FAR onJul–Sep, ties intact; freeze forOct–Dec, no refit/reselection.
Illustrative engineering budget, not health/legal standard. Report Brier/skill,
clipped logloss,fixed10bin reliability,ROC/AP,recall/precision/FAR/support;
finite[0,1],Brier skill>0,FAR≤1% screen and min100highhours/5stations/5blocks.
Seasonal prevalence shift14.1%→0.8%→10.1% may break calibration/policy; report
failure rather than tuning on evaluation. No such metrics computed yet.

`web_data/demo_20261016/`:24 historical forecasts across8 stations/countries,
3fixeddates2025-02-15,08-15,11-15,576hours. Station chosen lexicographically by
row coverage/valid coordinates only, not errors or outcomes. Catalog/stations/
individual files use version1.0.0 and model ID derived from actual checkpoint
SHA256. JSONschemas in`schemas/`; consumer contract`web_data/README.md`.
Forecast times08UTC→09..next08,observations retrospective,masked valuesnull,
observedzero preserved,negativepredictions preserved/flagged. All probabilities
null/statusnot_fitted. Public payload has no local absolute paths. Historical
research notice,operationalfalse; ERA5/input-delivery availability unresolved.
Do not show point scores as probabilities, missing as zero, invented uncertainty
bands or live forecasts. Future evaluated probabilities need versioned update.

6unit tests passed:chronological boundaries,mask/null/negative preservation,
wrongtimestamps/masks/probabilities rejection,coverage-only selection,unsafeIDs
and existing-output guards. All24 payloads/catalog validated offline against
Draft7 using installedsystemjsonschema; semantic UTC/horizon,hash/linkage/station
checks passed. Original input SHA256/size/mtime checked. Main5.18s,peakRSS213,076KiB
(~208MiB); zero fits/optimizersteps. Commit completed prep/docs/demo per standing
workflow. No network publication or push.

## 32. Local historical website with station map —2026-10-22

User requested the website and asked about a map. Implemented `website/` as
buildless HTML/CSS/JavaScript, consuming the existing immutable 24-forecast,
8-station historical JSON export only. Local review first; no publication,
push, new training, inference, scientific evaluation, calibration fit or downloads.

Launch from repository root: `python3 website/build.py --serve`, then open
`http://127.0.0.1:8765/`. Standard-library builder verifies archive hashes,
station/forecast identities and model versions; copies only public frontend
assets/referenced JSON to ignored `website/dist/`. Rebuilds only its own marked
output and refuses unmanaged directories/symlinks. Server exposes that generated
directory, not the research repository; loopback by default. CLI `--help` includes
configurable archive/output/host/port. No Node, external dependencies or GPU.

UI: clickable, keyboard-accessible geographic station coordinate map with
Mercator projection, latitude/longitude grid, zoom/fit; country/station/date
selectors; shareable URL selection; 24-hour forecast/later-observation chart;
hour inspection slider/pointer; accessible hourly table and original JSON
download. Map uses no downloaded tiles, administrative outlines or inferred
pollution surface; labels identify station countries. Only the 8 exported demo
stations appear, not the full research network.

Historical/non-operational notice prominent; all dates/hours explicitly UTC.
Missing observations remain null/gaps; observed zero and negative model outputs
are preserved, negative outputs flagged. Mean observation support displayed
separately from 24-hour forecast mean. Probabilities remain unavailable, no
confidence bands or health categories invented. About view explains validation
checkpoint reuse and unresolved real-time input availability. Fetch failures
clear stale station values and allow retry; request ordering protects rapid
selection changes. Existing fixture/result files unchanged.

Validation: 3 Python packaging tests pass (public-only byte-preserving build,
managed-output guards, corruption/path escape refusal). Installed Edge used
for 33 browser check groups, including all 24 actual forecasts, UTC
horizon/mask contract, gap/zero/negative path handling, means/table/chart values,
map projection/keyboard/filters/zoom, bookmark state, rapid changes and simulated
failure/retry. Layout overflow checks pass at 390/800/1300 CSS pixels. Desktop
and mobile previews inspected. Python compilation and Git whitespace checks pass.
Browser profile and generated build ignored; no browser/dependency installation.
See `website/README.md` and development-only browser harness for reproduction.

## 33. Satellite basemap and private hosted live station pilot —2026-10-22

User clarified they wanted satellite imagery and live data, then authorized
implementation of the recommended satellite map/current-measurement pilot.
Extended the existing site and deployed owner-private through the Sites skill.
URL: `https://pm25-atlas-live.almondslug8.chatgpt.site`.
Project ID retained in `website/hosted/.openai/hosting.json`:
`appgprj_6ada067e4370819182618fcd33408cbf`. Reuse it for future updates; do not
create another Site. Successful version/deployment/source identifiers are in
`website/hosted/deployment.json`. Research repository remains local with no
remote; only a sanitized, separate Site source repository was pushed. No
checkpoints, tensors, caches, research Git history or credentials were uploaded.

Satellite mode uses the officially listed EOX `s2cloudless_3857` 2016 Sentinel-2
mosaic under CC BY 4.0, with year/attribution visible. It is a historical basemap,
not current satellite imagery or an inferred pollution surface. Added pan,
keyboard pan, zoom and offline-coordinate fallback; no third-party map script.
Tile geometry matches the existing Mercator station projection.

Live view uses EEA UTD/E2a station PM2.5 observations, not CAMS model values or
live TCN output. Bounded Worker backend resolves official `/ParquetFile/urls`
lists, restricts station IDs and blob URLs, sequentially decodes pinned
`hyparquet` 1.31.5, caps bytes/files/rows and uses timeouts/concurrent-request
coalescing. `esbuild` 0.28.2 bundles the public frontend and reader into one
self-contained Worker; licenses retained. Node runtime was absent; a temporary
official Node 22 binary was downloaded with SHA256 verified, and small pinned
build dependencies installed. No existing model environment changed.

QC: requested station/pollutant6001, recognized µg/m³ units, hour aggregation,
Validity1, finite non-negative readings, completed one-hour intervals only.
Conflicting duplicate intervals become missing; identical duplicates deduplicated.
48-hour plot/table preserves null gaps and measured zero. No arbitrary upper
cutoff. PM10-based plausibility QC and PM10/NO2/O3 availability are NOT yet part
of this pilot, which is not a certified live model-input pipeline.

Initial actual audit: recent DEBB044/PL0008A/RO0065A/SI0001A/SK0008A readings,
latest completed intervals2026-10-22T12:00Z. Valid last48h counts47/48/48/48/45.
AT0ILL1/CZ0ALEG/HR0005A had no current hourly PM2.5 file in the official query;
UI says unavailable, no nearby/grid/old-data substitution. Compact dated evidence
in `website/live_pilot_audit_20261022.json`; details `website/LIVE_DATA.md`.
Six-hour measurement-age display freshness rule is explicit; fetch time shown
separately. Backend reuses successes for10min; open live view checks15min/on
visibility return/manual refresh. Source fetch failures explicit and retain any
cached reading's original fetch time. No closed-page observation archive or
scheduled task: provider updates upstream and hosted backend reads on request.
This website works without the user's laptop; its private URL requires login.

Historical24-forecast fixture remains byte-identical, with separate tab and
unavailable probabilities. TCN live forecasts remain disconnected. The required
past48h ERA5 is delayed about5days; a small live Forecast API probe for DEBB044
returned96h for six weather fields, but those are modelled past/forecast weather,
not ERA5 observations. No silent replacement, inference, retraining, calibration,
test evaluation or bulk historical download. Next model step: certify all live
input delivery/masks/scalers/context and evaluate weather-source shift separately
before daily08UTC inference and prospective logging.

Validation:6 backend tests+1 tile projection test+3 Python packaging tests pass;
33 historical browser check groups pass;12 real live browser groups pass including
all8 station states, real satellite loads/attribution/fallback, fresh-fetch versus
old-measurement distinction, network failure/retry and responsive layouts.
Desktop live/satellite preview inspected. Sites helper validated Worker ESM,
pushed matching sanitized source and packaged it; native deployment succeeded.
Unauthenticated hosted API correctly returns401; live response verified on the
identical local Worker, not through an authenticated production browser.
Local live launcher: `bash website/run_live.sh` (Node22+, pinned dependencies);
`python3 website/build.py --serve` still provides the static historical view.
Updated website/root docs and committed per standing preference.

## 34. Station-labelled interactive satellite map —2026-10-22

User clarified the map should be zoomable satellite imagery with individual
stations, not country-name labels. Replaced map labels with station IDs and
selected station name; added selected station ID/name strip and Zoom to station
control that centres local satellite imagery on the monitoring site. Satellite
mode hides the coordinate grid; country selection remains a filter only.

Added cursor-anchored scroll-wheel zoom, double-click zoom, plus/minus keyboard
zoom, two-pointer touch pinch and drag panning. Buttons and arrow-key pan retained.
Pointer mapping uses SVG screen transforms to respect mobile letterboxing.
Gesture previews transform existing layers and fetch new tiles on release;
wheel updates coalesce. Station taps/keyboard selection remain synchronized.

Five map browser check groups pass (all8 identities/no country map labels,
wheel/keyboard anchor behavior, double-click/local centering, drag/two-pointer
pinch and 390/800/1300px layouts). Three tile/zoom unit tests and3 Python packaging
tests pass; all33 historical browser checks pass. Desktop screenshot inspected.
No research/model/data changes or additional source collection.

Updated the SAME existing private Site and retained its audience/project ID;
latest deployment identifiers in `website/hosted/deployment.json`. Sanitized
source and matching archive verified by Sites helper. Site-provided temporary
test access stays in process/session memory only, never files or Git. Commit
the completed correction per standing workflow.

## 35. Live city labels and measured-PM2.5 marker colours —2026-10-22

User asked to go live with data, replace codes by city names and colour circles
by air quality. City/site labels now come from reviewed existing local EEA
municipality/station metadata, in separate `website/places.json`; original
historical export remains unchanged. Cities:Illmitz,Prague,Cottbus,Rijeka,
Katowice,Bucharest,Celje,Ružomberok. IDs remain internal API/selection keys only.

`station-feed.js` shares/de-duplicates selected-panel/map requests. All8 markers
load current EEA observations with at most3 concurrent map fetches, foreground
15min refresh and Refresh all stations. Backend's existing10min source cache,
QC/time limits remain unchanged. Map updates marker attributes without rebuilding
satellite tiles, retaining focus/gestures. Latest reports can have different
measurement times; tooltips include value/time, legend explicitly says latest
hourly PM2.5 independently of historical chart date.

`air-quality.js`: official EEA updated hourly PM2.5 component cutoffs5/15/50/90/140
µg/m³, continuous upper-inclusive boundaries for decimals; custom six-colour
green-to-purple palette and text legend. PM2.5 only, NOT full multi-pollutant AQI.
Missing, stale>6h, invalid/future and source-error data grey; zero is valid.
Minute ageing and foreground refresh clear misleading old colours. Selected
marker retains category fill; surrounding ring identifies selection. Colour
badge in selected live panel also identifies this component only.

Authenticated production API probe verified actual recent DEBB044 measurement
ending2026-10-22T14:00Z,4.371349µg/m³. Temporary Site-provided access stayed in
session/process memory and hidden stdin, never files/Git. This proves hosted
measurement ingestion; no live TCN inference, retraining, probability calibration,
scientific test evaluation or changes to frozen experiments. Current five recent
feeds and three unavailable feeds remain explicit; one transient Slovak timeout
was grey/error, recovered on a later test. No fake/map-imputed values.

Validation:3 new colour/city unit tests;13 real live browser groups including
all6 computed CSS fills, selected fill, city names and grey-state tests;5 map
browser groups;33 historical browser groups;3 tile/zoom and3 Python packaging
tests passed. Same private Site updated through matching sanitized source/archive;
latest identifiers in `website/hosted/deployment.json`. Documented in LIVE_DATA.md
and website verification. Preserve private access; 'live data' did not request
making the Site public. Commit completed work per standing preference.

## 36. Many-station live TCN experiment and cloud task —2026-10-22

User clarified the end goal is a live service forecasting many stations and
asked to do all feasible work toward it. Implemented and deployed frozen CPU
TCN inference, real multi-pollutant/weather inputs, durable prospective records,
a298-station website catalogue and a daily linked Sites cloud task. No training,
calibration, checkpoint selection or scientific test-set re-evaluation occurred.
Existing historical demo/results/source arrays/checkpoint remain unchanged.

Actual trained network:298 stations (DE100,PL50,RO30,SI18,SK30,CZ30,AT30,HR10).
`operational/export_runtime.py` reads the trusted unweighted epoch18 checkpoint
at `results/objective_experiment_runs_20261010/baseline/best_model.pt`, preserving
model version `tcn-static-unweighted-dev-20261010-epoch18-439ae817eeea` and frozen
train scalers/embedding indices/static context. Exports backend-only serving
weights/catalogue/oracle to ignored `website/hosted/runtime/`; reproducible, not
committed as model files. The owner-private Site bundle embeds the small weights;
no research Git/dataset/cache/checkpoint files were pushed. Public frontend
catalogue omits embeddings/static vectors.22 stations lack a municipality row
in local EEA metadata; their station names are explicit label fallbacks.

`website/hosted/worker/tcn.js` implements the actual causal convolutions,
GroupNorm(1), residuals, embedding/context projection and head on CPU.4 oracle
cases/96 outputs match PyTorch within1.91e-6µg/m³; two actual live-input cases
match within3.82e-6. `operational/verify_runtime.py` also checked all298 static
vectors against streamed/mapped original expanded NPZ rows. Typical local
oracle4-case total~150ms; no GPU or large tensor load needed to serve.

Real inputs: EEA dataset1/UTD PM2.5,PM10,NO2,O3, exact station/codes6001/5/8/7,
Validity1, hourly completed one-hour intervals with End timestamps, recognized
µg/m³, finite/non-negative, conflicting duplicates missing. Country/species
URL discovery shared/cached. Sequential bounded Parquet decoding:<=16 files,
<=8MiB/file,<=50k rows/file,<=200k cumulative, reducing recent rows between files.
No missing optional pollutant is treated as zero-observed.

**Inspected code corrections to earlier shorthand:** v6 cross-pollutant QC is
PM2.5>=50 AND>1.5×PM10 AND>PM10+20 (not>1.5×PM10+20). Legacy pandas interpolation
`limit=2,limit_area=inside` can fill the first2 positions of a longer internal
gap; serving matches this actual behavior and retains original masks. Training
weather used default km/h wind components; serving explicitly requests kmh and
uses u=-speed*sin(direction),v=-speed*cos(direction). Do not convert these frozen
model inputs to m/s or silently alter preprocessing.

Weather source is Open-Meteo **live Forecast API/modelled past**, past_days3,
forecast_days2,UTC. It is NOT delayed ERA5 history or fixed-lead previous runs.
All live predictions say source-shifted/experimental/operational=false; no old
validation metrics or calibrated probabilities transferred. Initial readiness:
>=36/48 observed PM2.5 hours, latest PM2.5<=6h before reference, >=42 complete
history-weather hours, all24 future-weather hours. Optional pollutants masked.
Negative predictions remain visible and flagged; no clipping.

Hosted Open-Meteo requests actually returned429 from shared server egress.
Verified solution: `operational/run_hosted.py` fetches weather externally in
batches10 and uploads through authenticated private `POST /api/weather?station=ID`.
Browser on-demand generation fetches provider weather directly with the same
upload path; no Site credential goes to the provider. Validates fresh declared
fetch age<=10min, coordinates, units, UTC/body size; timestamps/provenance retained.
R2 cached delivered weather may be reused<=3h. If either path gets a quota/error,
forecast fails explicitly. This is not a guarantee of unlimited provider access.

Sites manifest now binds R2 as `BUCKET`. One immutable object per model/station/
mode/reference stores forecast+complete input snapshot atomically; conditional
writes make retries/concurrent isolates first-writer-wins. Latest pointers use
ETag comparisons and never move backward. Withheld runs are retained too.
APIs: /api/health,/api/stations,/api/coverage,/api/forecast(GET/POST),/api/archive,
/api/run,/api/network,/api/weather,/api/evaluate,/api/automation,/api/runner.py.
Owner-private Sites dispatch authenticates writers; browser writes check Origin.
Do not make this Site public without adding writer authorization.

Rolling forecasts reference the current whole hour and target+1..+24; actual
collection/generation times are recorded. Rolling issue hour is another change
from08UTC training. Daily experiment accepts08:00–08:45UTC only, targets09..next08,
records late collection explicitly and never calls it an exact08as-of forecast.
It refuses elapsed first targets. Exact08issuance still needs pre-issue input
capture and verified on-time execution. Source-shifted skill needs prospective
evaluation before promoting to a validated operational service.

**Actual initial cloud rollout**, completed2026-10-22T15:32:53Z: current EEA PM2.5
files found for228 (DE100,PL50,RO30,SI18,SK30); no files returned for configured
AT/CZ/HR70stations. File discovery is not proof of current valid measurements.
224 issued24-hour forecasts (DE100,PL47,RO30,SI18,SK29), including2 reused hosted
smoke runs;4 withheld:PL0150A,PL0197A(old/missing PM2.5),PL0788A,SK0264A(insufficient
PM2.5 hours).0 request errors. All228 immutable inputs/output bundles independently
read back. Targets16UTC22Oct through15UTC23Oct were still future. Evidence:
`operational/initial_rollout_20261022.csv`, `deployment_audit_20261022.json`.
API/network has226 summary metadata records (222issued+4withheld); first2 smoke
runs predate summary metadata but their forecasts are present/readable. They
remain immutable; later runs naturally get metadata. Foreground direct reads
also supply marker colours. All observations retain original times and grey>6h.

Website adds separate Experimental forecast tab with real24h chart/table,
readiness and honest timing/source notices. Map has298 choices/markers with
city/site labels, crowded labels thinned; network summary avoids per-marker
full-year downloads. Foreground refresh at most24 stations,3 concurrent requests;
summary failure does not prevent direct reads, and older summaries cannot
replace newer readings or clear current error states. Eight-station/24-forecast
historical archive remains byte-identical; other stations show no archived demo
rather than inheriting another station's chart. Local Node adapter has only an
in-memory development store; hosted R2 is durable.

`POST /api/evaluate?station=ID&days=2` (also3/4) appends matured daily-run evaluations
using subsequently reported provisional targets, same QC and identical target
support for TCN and last originally observed-history persistence. Reports MAE,
RMSE,bias,n and missing pairs. No mature daily runs existed at initial verification;
API correctly returned no_run. Further elevated/rise/false-alarm diagnostics can
use retained snapshots/outputs; do not claim prospective skill before maturation.

Linked cloud task `Automation_744072ab7d7881919ae3433811ce464a` is enabled daily
08:00UTC, DTSTART2026-10-23; registration and linked get_site readback verified.
Task retrieves published credential-free client/instructions, obtains supported
Site service access fresh, batches weather, invokes hosted inference, checks
exact immutable readback, evaluates daily forecasts from2days earlier and reports
coverage/issued/withheld/errors. Writer path exercised before registration;
first future scheduled execution/timeliness are NOT yet observed. Service/source
credentials only passed via hidden stdin/process memory, never source/files/logs.
Native schedule saved state does not prove future successful updates.

Validation:10 operational tests,4-case runtime oracle,6 existing reader tests,
3 air-quality,3 satellite,3 Python packaging tests;33 original historical browser
groups and11 new real-network browser groups pass (including browser-direct
weather, input upload, network summary,24h output and390/800/1300px layouts).
Actual hosted R2 provisioning, writer/readback, production network summary,
Bucharest forecast and no-mature-run evaluation state verified. Desktop inspected.
Same existing owner-private Site/project/audience retained; final deployment
identifiers in `website/hosted/deployment.json`. Source checkout remains separate
at `/tmp/pm25-site-checkout`; research repository has no remote. Core serving
commit7964a5e; commit completed interface/docs/evidence per standing preference.
See `operational/README.md` for full reproduction, APIs and remaining validation.

## 37. Street basemap, numbered groups and functional priorities —2026-10-23 local

User asked what is missing functionally and proposed an IQAir-like coloured map,
less station clutter at wide zoom, a street/civil basemap with borders/city names,
numbered circles and nearby-station means. Implemented the map direction and
wrote `FUNCTIONAL_ROADMAP.md` prioritizing remaining functionality. UTC date of
this session's map verification/publication is2026-10-22, local Budapest23Oct.

Street basemap is now default: official browser-fetched OpenStreetMap standard
XYZ tiles, normal browser cache, origin referrer policy and visible OSM copyright
link. Tile usage policy inspected at
https://operations.osmfoundation.org/policies/tiles/ . Only visible tiles requested;
no prefetch/offline download/proxy, and no new map-library dependency. City/place
labels and borders are in the basemap; removed separate station-name map labels.
EOX2016 satellite layer remains optional with its own attribution, and offline
coordinates remain an explicit fallback. Source remains `website/satellite.js`,
now exposing `renderBasemap`; tile geometry/gesture code retained. Unchanged tile
layouts are reused across data/resize redraws rather than reloaded.

`website/map-clusters.js` groups geographically projected station points by screen
distance until centres are>=56 physical pixels apart; deterministic ID ordering,
weighted geometric centroids, and groups depend on location/zoom rather than
pollution values. Responsive SVG units keep badges readable on mobile. All298
identities appear once at the network fit; representative test yields9 desktop
or6 mobile circles. Zoom separates groups naturally; coincident sites remain
accessible through group member buttons. No administrative-area averaging or
untrained station insertion.

Main circle number is **rounded PM2.5 concentration inµg/m³, not an AQI score**.
For groups it is the arithmetic mean of recent valid reported concentrations.
Small badge is recent/total station support. Means exclude missing, invalid,
negative, future,>6h-old and source-error reports; measured0 remains valid.
Mean colour uses existing EEA PM2.5 component bands. Tooltips/group panel show
exact1-decimal mean, min/max, support and original measurement-time span. Latest
reports can have different timestamps; this is explicitly disclosed and is not a
population-weighted regional estimate. Selected group ring means the group
contains the selected station, not that its average is that station's value.

Click/Enter a group zooms to its bounds and opens a member list, including missing
sites; choose a city/site button to select and centre that individual station.
Group detail updates preserve list scroll/focus. Soft colour halos are optional
and identified as station/group visualization, **not a continuous pollution
surface**, interpolated concentration or inferred plume. A full-field map would
need a separately evaluated spatial model or gridded source. Do not fill gaps or
colour administrative areas as though station means establish conditions there.

Map refresh now prioritizes selected station plus up to23 visible stations nearest
the viewport centre. Pan/zoom/resize schedule bounded/coalesced refreshes; map
requests stay3 concurrent, pending views coalesce, existing15min foreground checks
remain. Older summary readings never overwrite newer/current-error states. Fixed
share URLs for selections outside the8-station historical fixture, including
country-filter changes. No forecast/model/input/scaler/schedule/prospective archive
protocol was changed and no new TCN forecasts were generated in this map work.

**Observed functional gap**: daily forecast input summaries from the first rollout
aged past6h during this session, so most groups correctly became grey; foreground
selected/visible stations still fetch recent observations. The daily forecast job
is NOT independent hourly collection of every station. First priority in the
roadmap is a separate network-wide measurement updater/storage, plus persistent
heartbeat/status for unattended runs. Next: map Measurements/Forecast selector
with synchronized+1..+24h playback, station/city search and shared view state,
prospective accuracy/persistence monitoring, strict pre08input capture and source
shift validation. First scheduled daily execution at23Oct08UTC is still future
and unverified; keep that distinct from enabled registration and verified writer.

Validation:4 new clustering/aggregation/street-tile tests pass, including all298
identities, deterministic groups/separation, coincident sites, zoom, mobile,
zeros and exclusion of stale/error/invalid reports.15 new full-network browser
checks pass with development-only synthetic aggregate cases; separate actual
R2 network summaries/current EEA reads used for desktop visual inspection. No
synthetic reading persisted or packaged.5 updated map-navigation browser groups
pass (street default, attribution, numbers, gestures, centre, satellite/offline,
keyboard and390/800/1300px layouts). All33 historical browser groups still pass;
updated assertions check group membership and tile-scale change rather than
one DOM marker per station or movement of a deliberately centred station.
3 packaging,3 geometry and3 air-quality tests also pass; Git whitespace clean.
Same owner-private Site/project/audience updated with exact sanitized source and
archive; latest native deployment identifiers in `website/hosted/deployment.json`.
Commit completed map/docs per standing preference; no research data/model changes.


## 38. Independent collection, forecast playback and prospective monitoring —2026-10-23

Implemented and published on the same owner-private Site using the Sites skill.
The original daily08UTC task `Automation_744072ab7d7881919ae3433811ce464a`
was found **paused** in native metadata on23Oct; preserve that state. Previous
section37's enabled/future wording describes the earlier inspection, not today's
state. No unattended forecast execution or strict08 delivery has been verified.

New distinct task `Automation_af287360d6308191a8b874c6f5dba393` is enabled
hourly at minute15UTC, DTSTART20261023T101500. Exact registration/native readback
verified; first unattended run remains unverified. It uses the published
`operational/run_hosted.py --maintenance`: collect every298 configured station,
and evaluate indexed issues from the last four days at execution hours10/16UTC,
so superseded indexed issues can still receive completed scores. No inference,
weather fetch or training. Credential supplied only through supported service
access in memory/hidden stdin. Do not create duplicate tasks or silently resume
the paused daily forecast task.

Backend additions: independent `observations/latest/` storage and metadata;
mutable latest records use CAS and preserve original source/measurement times,
prior readings plus explicit errors on acquisition failure. Serialized bounded
annual Parquet decoding per isolate, client concurrency3, no massive tensor
loading. Run start/heartbeat/finish/counts archives and latest pointers; UI flags
stalled, failed, overdue and paused separately. Schedule metadata is a last
verified snapshot, not proof of execution.

Forecast map index reuses immutable saved forecasts, no new inference: one
cohort per exact model/mode/reference with compact24-hour rows and explicit
coverage/finalization. Measurements/Forecast selector and+1..24h slider never
mix target timestamps. Withheld/negative/missing values stay excluded from group
means; negatives retain flags. City search folds accents, local saved places
and share links preserve extent/layer/cohort/lead. Static historical demo retained.

Accuracy summaries deduplicate each immutable run and keep rolling/daily/preissue
protocols separate. Completed windows default; partial windows require opt-in.
TCN/persistence identical hourly support, MAE/RMSE/bias, negative rates, country,
horizon, concentration and issue-to-target-rise bins, threshold precision/recall/
false alarms. Rise bins are hourly changes, not episode counts. Evaluations
retain source provenance and target masks; future observations excluded. Last14
issue days exposed; historical input/output archives preserved.

Prepared strict `--run --mode preissue`07:00–07:55UTC path rejects processing
or source receipt crossing08UTC, freezes input/output atomically and holds
results until08UTC. No preissue task registered; scheduler timeliness and weather
source shift remain unvalidated. Probabilities remain not fitted.

Validation:7 Node test files pass (11 input/inference/cutoff cases,8 service
cases, existing live/TCN/map/air-quality/geometry coverage);3 Python packaging
tests pass;18 functional browser groups and all33 historical browser groups
pass. Functional browser metrics fixtures are development-only and never
persisted/packaged. Desktop visual inspected with real EEA/saved-run examples.
Native final deployment/source IDs recorded in `website/hosted/deployment.json`.
Production refresh/index/evaluation evidence is recorded separately under
`operational/functional_audit_20261023.json`; consult actual support/counts there.
No research arrays/checkpoints/scalers overwritten and no training launched.

Production R2 returns short metadata pages despite requested limit1000; bounded
cursor pagination now follows them, tested for short pages, hard caps and cursor
loops. The initial migration stopped at cohort finalization before evaluation
because of this; durable observation/run writes survived. Latest-pointer
migration indexes only each station's current saved issue, not every older
archive. Older unindexed runs remain immutable and accessible through archive
APIs; do not claim the map/accuracy catalog covers the entire historical archive.
Saved daily08 outputs from23Oct were discovered during migration (e.g. PL0205A
generated08:28UTC), so daily outputs exist; schedule-to-execution linkage and
an exact08 information cutoff remain unverified. Do not erase those outputs.

Final production audit23Oct10:12UTC:298 durable observation summaries,224recent,
2stale,71unavailable,1source error(DEHE062), no metadata truncation. Current
map migration finalized225daily rows(222issued/3withheld) and3remaining rolling
rows. Evaluated225issued cases successfully: daily222cases/381paired observed
hours out of444elapsed targets, MAE1.57097TCN vs1.70626persistence; rolling3cases/
51paired hours of57elapsed, MAE2.74680vs2.45375. **All225windows partial; zero
completed-window scores.** These tiny, differently selected protocol cohorts do
not establish general skill; older rolling224-issued archive is not fully indexed.
All source clocks/missing hours/protocols preserved in compact evidence.

## 39. Course submission prepared —2026-12-04

User requested today's final course submission following a Hungarian assignment
requiring task identity/title, author/contributions,2–3 implementation paragraphs,
solution evidence/prompts/repo/screenshots and especially lessons learned. User
confirmed the private hand-in identity and course metadata, retained only in
the ignored submission directory. No official task number supplied; PM25-ATLAS is explicitly a
self-assigned project identifier, not an invented official assignment number.

`submission/2026-12-04/` contains the5-page Hungarian PDF, editable HTML, real
local historical-demo screenshot, instructions, safe check metadata, actual
browser-check transcript, Python-only demo launcher and ZIP packager. The report
includes3 implementation paragraphs, controlled offline metrics, exact earlier
user-prompt excerpts and7 concrete lessons. Distinguishes AI coding assistance,
development versus test, partial live windows, source shifts and forecast cutoffs.

Fresh Sites get_site: active publication at the same retained URL, custom access;
both daily forecast and hourly observations automations now **paused**. This
supersedes section38's earlier enabled-hourly state. No access/schedule change,
new publication, new inference/training or historical downloads in this work.
No assertion that today's live data or unattended operation was verified.

Today's checks:3 Python packaging tests and all33 historical browser groups pass.
Screenshot uses original Cottbus2025-11-15 JSON;8-station/24-forecast static demo
hashes preserved. PDF has5pages; accented text and page boundaries checked.
No Node runtime is currently on PATH; no new live/TCN backend test run claimed.

Packager requires clean committed Git state and a fresh output directory, builds
the static demo, copies unchanged selected evidence, creates/verifies an --all
Git bundle, writes checksums and tests ZIP integrity. Generated csomag/ and ZIP
are ignored; small original submission documents are versioned. Existing research
repo still has no remote; portable bundle provides a cloneable repo, no public
GitHub URL invented. Full training reproduction requires separate ignored data
and weights; static demonstration needs only Python3 and a browser. Stop owned
preview servers on teardown. Follow standing preference to commit final work.


### Submission assignment identity corrected —2026-12-04

User subsequently supplied the exact official assignment: **W2. Levegőminőség-
előrejelző**, open AQ stations + meteorological services + historical pollution,
map current conditions and use AI to forecast the next hours. This supersedes
section39's missing-task-number state. The HTML/PDF, hand-in instructions and
check metadata now contain W2 and its exact Hungarian brief; PM2.5 Atlas remains
the application name. Existing PM2.5 scope and live-prototype limitations remain
explicit. Rebuild a fresh W2-named ZIP under ignored csomag_W2/; preserve the
earlier package as an older snapshot. No model, source data or hosted access/
schedule changes are authorized by this clarification or performed.


## 40. W2 live verification, public read access and final polish —2026-12-04

User requested all five improvements from review and explicitly selected a
public demonstration. Same retained Site/project now has **public read access**
at https://pm25-atlas-live.vigh2003.chatgpt.site/ (literal native deployment URL;
previous almondslug8 origin now redirects). Owner access retained. Both cloud
automations remain paused; no duplicate, resume or new schedule created.

The original Python probe's403/1010 was a client/edge issue: JavaScript fetch
and an accurately identified PM25-Atlas-Research/1.0 Python client work with
supported access. CLI identifies itself and refuses redirects; canonical URL
updated. Initial whole-network collection stopped on307 during the origin
change, preserving credential isolation. Restart at canonical URL completed
all298 attempts/readbacks:194recent,1stale,103unavailable,0request errors.

Real current Cottbus observation2026-12-04T10UTC4.737585ug/m3; frozen TCN
generated at10:31:37UTC,24 targets11UTC4Dec–10UTC5Dec. Immutable input/output
readback verified, original model/scalers unchanged, no training or historical
dataset downloads. `operational/live_forecast_example_20261204.json` retains
output/provenance hash; raw verification inputs stay ignored runtime artifacts.
This verifies execution, not prospective skill for future target values.

UI: compact intro, map forward, search before country/site, saved/share controls
collapsed; explicit static-versus-live notices, disabled nonfunctional static
actions, expired forecast guidance. New future-only6h/24h averages with support
and future peak/time; elapsed hours excluded, negative outputs retained/flagged,
bad timelines refused. Generating a new forecast synchronizes the map cohort.

Public mutations fail closed. Native runtime secrets PM25_OWNER_EMAIL and
PM25_UPDATE_KEY authorize either trusted Sites owner identity or a separate
updater header. Service bearer alone supplies no owner identity. No credentials
in code, bundles, docs or logs. Anonymous reads succeed; all tested anonymous
mutations and forged owner-identity header denied. `/api/session` exposes only
a boolean; public viewer can inspect freshly saved forecasts, owner may sign
in to generate. Future automation needs authorized updater configuration before
explicit resumption; do not assume public audience grants writer access.

Final deployed source4c65b68db3105bb611e29aa1f00a4e4eff85f8f9, deployment
appgdep_6b12996c67e08191b7c417349d9fb986, native env revision1. Full identifiers
in website/hosted/deployment.json. Public API/browser evidence in
operational/public_demo_audit_20261204.json; both schedules read back paused.

Validation:9 Node test files pass, including owner/updater access and future-only
summary cases;3 Python packaging tests,33 historical and20 functional browser
groups pass. Compiled Worker mutations also denied without runtime identity.
Real anonymous hosted browser screenshot inspected:194-station collection is
separate from the one current Cottbus forecast. Public reads require no sign-in.

Submission HTML/PDF/instructions refreshed with real current screenshot, public
URL and source-shift/partial-coverage caveats. Portable ZIP adds self-contained
Node22 live Worker export plus loopback launcher, no npm/dependency installation
needed; `python3 bemutato.py --live` uses live EEA/weather and frozen CPU model.
Local records are ephemeral until process stops. Python-only8-station/24-case
historical fallback remains. Compiled frozen inference weights included in the
ZIP; original PyTorch checkpoints, training arrays/envs and credentials excluded.
Generated csomag_W2_vegleges/ and final ZIP ignored; earlier packages preserved.
Commit verified changes and test the actual final package before handoff.


## 41. Public interface cleanup —2026-12-04

User requested removal of information ordinary visitors do not need. Simplified
public UI around station readings, map and forecasts. Removed course code,
archive counter, empty probability card, disabled generation/sign-in explanation,
model/input/timing jargon, repeated caveats and tile/debug status. Kept UTC
update/target timestamps, expired/missing states, support counts and one concise
experimental-forecast warning. Source/attribution and optional map explanation
remain available; hourly tables/download remain under details.

Operational heartbeat/schedule panels, accuracy diagnostics, model/archive
metadata and generation/input controls now live in closed owner-only details.
Public boot does not fetch maintenance/accuracy endpoints. Role presentation
uses the existing server-authorized session boolean; backend write protection,
public audience and paused schedules unchanged. No model/data/source definition,
training, inference or dataset changes. A forecast-slider loading race found
during QA was fixed by disabling the slider while a new catalog loads.

Validation:12 new anonymous-public browser groups pass, including no maintenance
fetches or visible owner controls, concise public copy, timestamps/caveat/future
summary, map timeline, past forecasts and390/800/1300px layouts. All20 owner
functional groups,33 historical browser groups,9 Node files and3 Python package
tests pass. Preview --public-preview exists only for local QA; served check
pages are excluded from production. Deployed source/deployment IDs in
website/hosted/deployment.json. Earlier course ZIP/PDF preserved as the prior
submission snapshot; this bounded task updates the live website and source.


## 42. Deterministic scheduled runner prepared and live-tested —2026-12-04

User requested automatic hourly observations and daily frozen-network inference
without an agent. Implemented operational/scheduled_update.py, hardened
run_hosted.py and .github/workflows/pm25-update.yml. No LLM, prompts, retraining
or authoring-session credential needed at runtime; only native PM25_UPDATE_KEY
provided through a runner's managed secret environment. CLI now supports
noninteractive key-only authorization and retains partial reports on processing
failures; existing reports are refused before writes. All API origins remain
allowlisted and redirects refused.

Cron plan: hourly minute15UTC except07; daily07:15UTC prepares08-reference
forecasts before cutoff, held until08UTC. Client stops new preissue requests
after07:55; backend independently refuses source/processing crossing08. Delayed
preissue jobs fail, never backdate or silently change to another issue policy.
Global process lock, CI concurrency/40min limit, unique reports, timeout/failure/
coverage classification and3-day CI report retention included. This remains
source-shifted inference and not a validated operational skill claim.

Critical activation boundary: current Sites tools expose only agent-based tasks,
not ordinary cron controls, and this local session is not an always-on server.
GitHub plugin discovered and offered through Plugin Management; latest confirmed
state remains not installed/connected. Thus no GitHub repository, secret or
active scheduled run was created. Workflow is ready, NOT enabled unattended
collection. Keep the two legacy agent tasks paused; do not describe them as the
new scheduler or create duplicates. User must add/connect GitHub (or supply an
authorized always-on runner) to complete cloud activation. No local cron daemon
installed in this ephemeral session. No public/private GitHub repo invented.

Live deterministic smoke at2026-12-04T16:16UTC completed collection plus one
current Cottbus rolling forecast and immutable input/output readback using the
ordinary Python runner with key-only access. Evidence:
operational/deterministic_runner_audit_20261204.json. This is actual deterministic
execution, not proof of a scheduled07:15 run. No raw/tensor/checkpoint overwrite.

10 scheduler cases +3 package cases pass, including UTC cutoff/DST-offset
conversion, refusal of late runs, no prompt/missing secret, overlap prevention,
timeout/failure reports, output preservation and service-token independence.
9 Node files pass, including pre08 cutoff/release tests and a new growing-cohort
retry case. YAML parsed and UTC cron/concurrency/read-only repo permissions
checked. Cohort finalization now records actual indexed coverage when retries
add stations. Worker health treats window_closed counts as incomplete execution.

Self-contained minimal runner exporter includes only workflow,2 stdlib scripts,
tests,guide and source hashes; excludes research data,weights,credentials and
research Git history. Export only after clean committed state, verify exported
tests, preserve existing outputs. Site publishes updated updater source and
external-cron instructions; public UI/audience/write protection unchanged.
Native final deployment identifiers in website/hosted/deployment.json.


## 43. Free-only GitHub Actions policy —2026-12-04

User authorized GitHub Actions conditional on it being completely free. Current
official GitHub billing documentation confirms standard public hosted runners
are free; artifact/cache storage can be billed separately. Configured the small
runner repo to be PUBLIC only, ubuntu-latest standard runner, with no artifact
upload/cache/package/LFS features. This supersedes section42's3-day artifact
retention plan. Normal logs/job summaries carry execution counts instead.

Added a job-level gate before runner allocation:
`${{ toJSON(github.event.repository.private) == 'false' }}`. Only literal boolean
false passes; private/unknown/string flags skip rather than consume private-repo
compute. No fallback to private/larger/custom runners is authorized. Publish
only the minimal runner export, not research source/history/data/weights. The
existing Site/provider limits remain separate from this GitHub cost policy.

Latest GitHub discovery still confirms not installed/connected. Thus no remote
repo, Actions secret, enabled timer or scheduled cloud execution exists yet.
Do not say automatic updates are active. User must add/connect GitHub before
account-level provisioning can continue. Existing offered connection was not
duplicated. No paid plan/payment method or new hosting service configured.

Parsed workflow and checked public-only gate, standard runner, absence of
artifact/cache uploads, minimal repo permissions and unchanged UTC cron;13
Python cases pass. Export manifest records the free-only policy and pending
activation. Official billing reference:
https://docs.github.com/en/billing/concepts/product-billing/github-actions


## 44. Owner-selected full GitHub repository —2026-12-04

The owner clarified that the whole tracked project should use the existing
public repository https://github.com/balazsvigh/pm25_forecasting, matching the
local directory. This supersedes section43's minimal-export-only publication
restriction. Configured origin to this URL; GitHub REST reported public, empty,
default branch main. No bulk dataset/checkpoint publication is requested.

Publication review found614 tracked files,718 historical blobs, no tracked
credential/environment files or bulk arrays/checkpoints; common private-key
and token patterns had no findings. Largest blob668097bytes; unique blobs
total14953588bytes. Local git status was clean before documentation updates.
GitHub plugin installation exposes no usable GitHub tools in this session.
Official GitHub CLI installed in /tmp; browser device authentication is pending.
A configured remote is not a successful push or activated timer. Next steps:
authenticate, push main, securely configure PM25_UPDATE_KEY, verify Actions
and a manually dispatched smoke run. Preserve free public standard runners,
no artifacts/caches, existing paused agent schedules and data/model outputs.


## 45. GitHub cloud smoke verified —2026-12-04

Owner pushed main and added PM25_UPDATE_KEY through GitHub settings. Public
REST confirms main=e5b6c74bc55a4ab5e0a0a5944424114726a7107a and workflow441164601
active. Manual workflow_dispatch run47385565660 succeeded, completed17:19:12UTC.
Website public readback confirms DEBB044 recent observation ending17UTC, checked
17:18:46UTC, and a new rolling_experimental forecast generated17:19:00UTC for
18UTC4Dec through17UTC5Dec. Observation counts1/1recent; forecasts1/1issued,
weather uploaded1. No training or historical download occurred.

Evidence: operational/github_actions_activation_20261204.json. First unattended
cron execution and next real preissue preparation/release are not yet verified.
Hourly collection at minute15 except07UTC; preissue07:15UTC, release08UTC.
Legacy agent automations remain paused. Site service-status schedule metadata
still represents paused legacy schedules; do not mistake it for GitHub state.
CLI remains unauthenticated here; plugin exposes no GitHub write tools.


## 46. Private hand-in and neutral public description —2026-12-04

User requires a neutral repository description with no personal/course details.
Hand-in PDFs, editable sources and screenshots belong under ignored submission/.
Do not add them to Git or force-add ignored PDFs. Technical report must be English,
cover limitations accurately, omit implementation-language lists and contribution/
AI-assisted labels, and include meaningful real prompt excerpts. Separate one-page
Hungarian personal reflection emphasizes building a website and a neural forecast
without prior experience, with AI help, plus data quality and verification lessons.
Private original engineering memory is preserved under submission/2026-12-04/
private_final/. Existing public history contained the earlier hand-in; deleting a
tracked file alone does not erase it. Prepare and verify a filtered history before
requesting authorization for any remote history replacement. No secrets in PDFs.


### Public interface screenshot explicitly approved —2026-12-04

User explicitly requested committing the root image
`Képernyőkép 2026-12-04 231143.png` and using it in the private technical PDF.
This one public interface image is an exception to section46's hand-in screenshot
exclusion. The README may embed it. Private PDFs and their editable sources remain
ignored under submission/. The source image must not be modified or regenerated.
