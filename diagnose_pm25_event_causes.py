#!/usr/bin/env python3
"""
diagnose_pm25_event_causes.py

Cause-oriented diagnostics for post-decision-time PM2.5 rises.

Designed for the pm25_forecasting multicountry dataset:
  processed/samples_all_stations.npz
  processed/sample_index.csv
  processed/feature_names.json
  processed/stations.csv

Optionally aligns one or more model runs containing test_predictions.npz.

This tool does NOT claim causal identification from AQ/weather alone.
Instead it extracts event morphology and evidence/signatures useful for
distinguishing plausible mechanisms such as stagnant humid conditions,
regional transport, local combustion/traffic, PM-dominated aerosol/smoke,
precipitation-associated changes, and possible sensor anomalies.

Outputs:
  events.csv
  severity_summary.csv
  signature_summary.csv
  onset_hour_summary.csv
  model_by_rise_bin.csv
  model_event_metrics.csv
  country_summary.csv
  station_summary.csv
  top_events.csv
  metadata.json
  plots/*.png
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

try:
    import matplotlib.pyplot as plt
except Exception:
    plt = None


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--dataset-dir", required=True,
                   help="Dataset root or processed directory.")
    p.add_argument("--run", action="append", default=[],
                   help="NAME=RUN_DIR. May be supplied multiple times.")
    p.add_argument("--out-dir", required=True)

    p.add_argument("--min-rise", type=float, default=3.0,
                   help="Minimum max post-issue rise (ug/m3) to call an event.")
    p.add_argument("--relative-rise", type=float, default=0.25,
                   help="Minimum relative rise as fraction of issue PM2.5.")
    p.add_argument("--baseline-hours", type=int, default=3,
                   help="History hours used for issue-time baseline median.")
    p.add_argument("--sustained-hours", type=int, default=2,
                   help="Consecutive hours required for onset.")
    p.add_argument("--onset-fraction", type=float, default=0.35,
                   help="Fraction of total rise used for onset threshold.")
    p.add_argument("--onset-min-absolute", type=float, default=2.0,
                   help="Minimum absolute increase used for onset threshold.")
    p.add_argument("--top-n", type=int, default=250)
    p.add_argument("--no-plots", action="store_true")
    return p.parse_args()


def processed_dir(root: str) -> Path:
    p = Path(root)
    if (p / "samples_all_stations.npz").exists():
        return p
    if (p / "processed" / "samples_all_stations.npz").exists():
        return p / "processed"
    raise FileNotFoundError(f"Cannot find samples_all_stations.npz under {p}")


def load_feature_names(proc: Path) -> dict:
    with open(proc / "feature_names.json") as f:
        return json.load(f)


def safe_float(x):
    try:
        x = float(x)
        return x if np.isfinite(x) else np.nan
    except Exception:
        return np.nan


def masked(a, m):
    x = np.asarray(a, dtype=np.float64).copy()
    mm = np.asarray(m) > 0.5
    x[~mm] = np.nan
    return x


def nanmedian_tail(x, n):
    q = x[-max(1, n):]
    return float(np.nanmedian(q)) if np.isfinite(q).any() else np.nan


def first_sustained_crossing(x, threshold, n_consecutive):
    good = np.isfinite(x) & (x >= threshold)
    n = max(1, int(n_consecutive))
    for i in range(len(x) - n + 1):
        if np.all(good[i:i+n]):
            return i
    return None


def longest_run(mask):
    best = cur = 0
    for v in mask:
        if v:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best


def circular_wind_change_deg(u0, v0, u1, v1):
    if not all(np.isfinite([u0, v0, u1, v1])):
        return np.nan
    a = math.degrees(math.atan2(v0, u0))
    b = math.degrees(math.atan2(v1, u1))
    return abs((b - a + 180.0) % 360.0 - 180.0)


def get_station_meta(proc: Path) -> pd.DataFrame:
    path = proc / "stations.csv"
    if not path.exists():
        return pd.DataFrame()
    df = pd.read_csv(path)
    # Normalize common names.
    ren = {}
    for c in df.columns:
        lc = c.lower()
        if lc in ("stationid", "station_id", "airqualitystation"):
            ren[c] = "station_id"
        elif lc in ("lat", "latitude"):
            ren[c] = "latitude"
        elif lc in ("lon", "longitude"):
            ren[c] = "longitude"
    return df.rename(columns=ren)


def parse_runs(items):
    out = {}
    for item in items:
        if "=" not in item:
            raise ValueError(f"--run must be NAME=DIR, got: {item}")
        name, path = item.split("=", 1)
        out[name.strip()] = Path(path)
    return out


def find_prediction_file(run_dir: Path) -> Path:
    candidates = [
        run_dir / "test_predictions.npz",
        run_dir / "predictions_test.npz",
    ]
    for p in candidates:
        if p.exists():
            return p
    raise FileNotFoundError(f"No test_predictions.npz in {run_dir}")


def identify_prediction(npz) -> str:
    preferred = ["pred_tcn", "pred_gru", "pred_xgboost", "pred", "y_pred"]
    for k in preferred:
        if k in npz.files:
            return k
    for k in npz.files:
        if "pred" in k.lower():
            return k
    raise KeyError(f"Could not identify prediction array; keys={npz.files}")


def identify_truth(npz) -> Optional[str]:
    for k in ["y_test", "y_true", "y", "target"]:
        if k in npz.files:
            return k
    return None


def identify_mask(npz) -> Optional[str]:
    for k in ["y_mask_test", "y_mask", "mask_test", "mask"]:
        if k in npz.files:
            return k
    return None


def identify_t0(npz) -> Optional[str]:
    for k in ["t0_test", "t0", "decision_time", "decision_time_test"]:
        if k in npz.files:
            return k
    return None


def build_prediction_lookup(run_dir: Path):
    p = find_prediction_file(run_dir)
    z = np.load(p, allow_pickle=False)
    pk = identify_prediction(z)
    tk = identify_t0(z)
    pred = np.asarray(z[pk])

    if pred.ndim == 1:
        pred = pred[:, None]

    t0 = np.asarray(z[tk]) if tk else None
    truth_k = identify_truth(z)
    mask_k = identify_mask(z)

    return {
        "path": str(p),
        "pred_key": pk,
        "pred": pred,
        "t0": t0,
        "truth": np.asarray(z[truth_k]) if truth_k else None,
        "mask": np.asarray(z[mask_k]) if mask_k else None,
    }


def severity_bin(rise):
    if not np.isfinite(rise):
        return "unknown"
    if rise < 3: return "<3"
    if rise < 5: return "3-5"
    if rise < 10: return "5-10"
    if rise < 15: return "10-15"
    if rise < 25: return "15-25"
    if rise < 40: return "25-40"
    return "40+"


def peak_bin(peak):
    if not np.isfinite(peak):
        return "unknown"
    if peak < 10: return "<10"
    if peak < 15: return "10-15"
    if peak < 25: return "15-25"
    if peak < 35: return "25-35"
    if peak < 50: return "35-50"
    return "50+"


def classify_signature(row):
    """
    Heuristic evidence labels, intentionally not causal claims.
    """
    tags = []
    hum = row.get("humidity_at_peak", np.nan)
    hum0 = row.get("humidity_issue", np.nan)
    wind = row.get("wind_speed_at_peak", np.nan)
    precip = row.get("precip_sum_to_peak", np.nan)
    pm10_delta = row.get("pm10_delta_to_peak", np.nan)
    no2_delta = row.get("no2_delta_to_peak", np.nan)
    o3_delta = row.get("o3_delta_to_peak", np.nan)
    rise = row.get("rise_abs", np.nan)
    ratio = row.get("pm25_to_pm10_at_peak", np.nan)

    if np.isfinite(hum) and hum >= 90 and (not np.isfinite(wind) or wind <= 2.0):
        tags.append("humid_stagnant")
    if np.isfinite(precip) and precip > 0.2:
        tags.append("precipitation_present")
    if np.isfinite(wind) and wind <= 1.5:
        tags.append("low_wind")
    if np.isfinite(no2_delta) and no2_delta >= 8:
        tags.append("NO2_co-rise_combustion_traffic_signature")
    if np.isfinite(pm10_delta) and np.isfinite(rise):
        if pm10_delta >= max(5.0, 0.5 * rise):
            tags.append("PM10_co-rise")
        elif rise >= 5 and pm10_delta < 0.25 * rise:
            tags.append("PM25_dominant_rise")
    if np.isfinite(ratio) and ratio >= 0.75:
        tags.append("high_PM25_PM10_fraction")
    if np.isfinite(o3_delta) and o3_delta <= -10:
        tags.append("O3_drop")
    if np.isfinite(hum0) and np.isfinite(hum) and hum - hum0 >= 10:
        tags.append("humidity_rise")
    if not tags:
        tags.append("unclassified")
    return "|".join(tags)


def main():
    args = parse_args()
    proc = processed_dir(args.dataset_dir)
    out = Path(args.out_dir)
    plots = out / "plots"
    out.mkdir(parents=True, exist_ok=True)
    if not args.no_plots:
        plots.mkdir(parents=True, exist_ok=True)

    meta = load_feature_names(proc)
    hist_names = meta["history_features"]
    fc_names = meta["future_weather_features"]
    H = int(meta.get("history_hours", 48))
    horizon = int(meta.get("horizon_hours", 24))

    hi = {n: i for i, n in enumerate(hist_names)}
    fi = {n: i for i, n in enumerate(fc_names)}

    z = np.load(proc / "samples_all_stations.npz", allow_pickle=False)
    idx = pd.read_csv(proc / "sample_index.csv")
    if len(idx) != len(z["y"]):
        raise RuntimeError("sample_index.csv and NPZ sample counts differ")

    Xh = z["X_hist"]
    Xhm = z["X_hist_mask"]
    Xf = z["X_weather_fc"]
    Xfm = z["X_weather_fc_mask"]
    y = z["y"]
    ym = z["y_mask"]
    t0_all = pd.to_datetime(z["t0"])

    station_meta = get_station_meta(proc)
    station_lookup = {}
    if not station_meta.empty and "station_id" in station_meta.columns:
        station_lookup = station_meta.set_index("station_id").to_dict("index")

    runs = parse_runs(args.run)
    pred_runs = {name: build_prediction_lookup(path) for name, path in runs.items()}

    # Align predictions using (t0, station) occurrence order. Normally test predictions
    # are a subset of dataset rows and t0 is sufficient only when combined with station.
    pred_by_row: Dict[str, Dict[int, np.ndarray]] = {}
    for name, r in pred_runs.items():
        if r["t0"] is None:
            print(f"[warn] {name}: no t0 in prediction file; model metrics skipped")
            pred_by_row[name] = {}
            continue

        rt = pd.to_datetime(r["t0"])
        # Build dataset rows grouped by timestamp in their existing order.
        groups = {}
        for j, tt in enumerate(t0_all):
            groups.setdefault(np.datetime64(tt.to_datetime64()), []).append(j)

        counters = {}
        mapping = {}
        misses = 0
        for j, tt in enumerate(rt):
            key = np.datetime64(tt.to_datetime64())
            pos = counters.get(key, 0)
            candidates = groups.get(key, [])
            if pos < len(candidates):
                mapping[candidates[pos]] = r["pred"][j]
                counters[key] = pos + 1
            else:
                misses += 1
        pred_by_row[name] = mapping
        print(f"[info] {name}: aligned {len(mapping):,}/{len(r['pred']):,} predictions"
              + (f", misses={misses:,}" if misses else ""))

    rows = []
    n = len(y)
    print(f"[info] dataset: {n:,} samples, history={H} h, horizon={horizon} h")

    for i in range(n):
        yy = masked(y[i], ym[i])
        if not np.isfinite(yy).any():
            continue

        hist_pm = masked(Xh[i, :, hi["pm2_5"]], Xhm[i, :, hi["pm2_5"]])
        issue = nanmedian_tail(hist_pm, args.baseline_hours)
        if not np.isfinite(issue):
            continue

        peak_j = int(np.nanargmax(yy))
        peak = float(yy[peak_j])
        rise = peak - issue
        rel = rise / max(issue, 1.0)

        # Keep all samples in output, with is_rise_event flag, so less-extreme
        # behavior remains diagnosable.
        is_event = bool(rise >= args.min_rise and rel >= args.relative_rise)

        onset_thr = issue + max(args.onset_min_absolute,
                                args.onset_fraction * max(rise, 0.0))
        onset_j = first_sustained_crossing(
            yy, onset_thr, args.sustained_hours
        ) if rise > 0 else None

        valid = np.isfinite(yy)
        above15 = valid & (yy >= 15)
        above25 = valid & (yy >= 25)
        above35 = valid & (yy >= 35)
        above50 = valid & (yy >= 50)

        rec = {
            "dataset_row": i,
            "station_id": idx.iloc[i].get("station_id", ""),
            "country": idx.iloc[i].get("country", ""),
            "decision_time_utc": str(idx.iloc[i].get(
                "decision_time_utc", t0_all[i])),
            "issue_pm25": issue,
            "target_mean_pm25": float(np.nanmean(yy)),
            "target_median_pm25": float(np.nanmedian(yy)),
            "peak_pm25": peak,
            "peak_lead_h": peak_j + 1,
            "rise_abs": rise,
            "rise_relative": rel,
            "rise_bin": severity_bin(rise),
            "peak_bin": peak_bin(peak),
            "is_rise_event": is_event,
            "onset_threshold": onset_thr,
            "onset_lead_h": (onset_j + 1) if onset_j is not None else np.nan,
            "hours_to_peak_from_onset": (
                peak_j - onset_j if onset_j is not None else np.nan
            ),
            "rise_rate_to_peak": (
                rise / max(1, peak_j + 1)
            ),
            "valid_target_hours": int(valid.sum()),
            "hours_ge_15": int(above15.sum()),
            "hours_ge_25": int(above25.sum()),
            "hours_ge_35": int(above35.sum()),
            "hours_ge_50": int(above50.sum()),
            "longest_run_ge_15": longest_run(above15),
            "longest_run_ge_25": longest_run(above25),
        }

        # Historical pollutant values at issue and deltas to last observed history.
        for pol in ["pm10", "no2", "o3"]:
            if pol in hi:
                hp = masked(Xh[i, :, hi[pol]], Xhm[i, :, hi[pol]])
                rec[f"{pol}_issue"] = nanmedian_tail(hp, args.baseline_hours)

        # Future weather is forecast weather available at issue time.
        # Extract issue-ish first step and value at PM2.5 peak.
        weather = {}
        for base, fcname in [
            ("temperature", "temperature_2m_fc"),
            ("humidity", "relative_humidity_2m_fc"),
            ("pressure", "pressure_msl_fc"),
            ("precip", "precipitation_fc"),
            ("wind_u", "wind_u_10m_fc"),
            ("wind_v", "wind_v_10m_fc"),
        ]:
            if fcname in fi:
                arr = masked(Xf[i, :, fi[fcname]], Xfm[i, :, fi[fcname]])
                weather[base] = arr
                rec[f"{base}_issue"] = arr[0] if len(arr) else np.nan
                rec[f"{base}_at_peak"] = arr[peak_j] if peak_j < len(arr) else np.nan

        if "wind_u" in weather and "wind_v" in weather:
            u, v = weather["wind_u"], weather["wind_v"]
            ws = np.sqrt(u*u + v*v)
            rec["wind_speed_issue"] = ws[0]
            rec["wind_speed_at_peak"] = ws[peak_j]
            rec["wind_direction_change_deg"] = circular_wind_change_deg(
                u[0], v[0], u[peak_j], v[peak_j]
            )

        if "precip" in weather:
            rec["precip_sum_to_peak"] = float(
                np.nansum(weather["precip"][:peak_j+1])
            )
        if "humidity" in weather:
            rec["humidity_change_to_peak"] = (
                rec["humidity_at_peak"] - rec["humidity_issue"]
            )
        if "pressure" in weather:
            rec["pressure_change_to_peak"] = (
                rec["pressure_at_peak"] - rec["pressure_issue"]
            )

        # We do not have future pollutant covariates in this NPZ, so pollutant
        # co-rise cannot be directly measured here. Record this explicitly.
        for pol in ["pm10", "no2", "o3"]:
            rec[f"{pol}_delta_to_peak"] = np.nan

        # PM2.5/PM10 ratio at issue can still be informative.
        pm10_issue = rec.get("pm10_issue", np.nan)
        rec["pm25_to_pm10_issue"] = (
            issue / pm10_issue if np.isfinite(pm10_issue) and pm10_issue > 0 else np.nan
        )
        rec["pm25_to_pm10_at_peak"] = np.nan

        sm = station_lookup.get(rec["station_id"], {})
        for k in ["latitude", "longitude", "station_type", "area_type", "station_name"]:
            if k in sm:
                rec[k] = sm[k]

        # Model metrics for rows belonging to each model's test set.
        for name, mapping in pred_by_row.items():
            pp = mapping.get(i)
            if pp is None:
                rec[f"{name}_available"] = False
                continue
            pp = np.asarray(pp, dtype=float).reshape(-1)
            L = min(len(pp), len(yy))
            good = np.isfinite(yy[:L]) & np.isfinite(pp[:L])
            rec[f"{name}_available"] = True
            if good.any():
                err = pp[:L][good] - yy[:L][good]
                rec[f"{name}_mae"] = float(np.mean(np.abs(err)))
                rec[f"{name}_rmse"] = float(np.sqrt(np.mean(err**2)))
                rec[f"{name}_bias"] = float(np.mean(err))
                if peak_j < L and np.isfinite(pp[peak_j]):
                    rec[f"{name}_pred_at_true_peak"] = float(pp[peak_j])
                    rec[f"{name}_peak_error"] = float(pp[peak_j] - peak)
                    rec[f"{name}_under_at_peak"] = float(peak - pp[peak_j])
                rec[f"{name}_pred_peak"] = float(np.nanmax(pp[:L]))
                rec[f"{name}_pred_peak_lead_h"] = int(np.nanargmax(pp[:L])) + 1

        rows.append(rec)

        if (i + 1) % 50000 == 0:
            print(f"[info] extracted {i+1:,}/{n:,}")

    ev = pd.DataFrame(rows)
    ev["signature"] = ev.apply(classify_signature, axis=1)
    ev.to_csv(out / "events.csv", index=False)

    # Event subset.
    E = ev[ev["is_rise_event"]].copy()
    print(f"[info] rise events: {len(E):,}/{len(ev):,} "
          f"({100*len(E)/max(1,len(ev)):.1f}%)")

    # Summaries.
    sev = E.groupby("rise_bin", observed=False).agg(
        n=("rise_abs", "size"),
        median_rise=("rise_abs", "median"),
        mean_rise=("rise_abs", "mean"),
        median_peak=("peak_pm25", "median"),
        median_onset_h=("onset_lead_h", "median"),
        median_peak_h=("peak_lead_h", "median"),
        median_rise_rate=("rise_rate_to_peak", "median"),
        median_issue_pm25=("issue_pm25", "median"),
    ).reset_index()
    order = ["3-5","5-10","10-15","15-25","25-40","40+"]
    sev["__order"] = sev["rise_bin"].map({x:i for i,x in enumerate(order)})
    sev = sev.sort_values("__order").drop(columns="__order")
    sev.to_csv(out / "severity_summary.csv", index=False)

    sig_rows = []
    for _, r in E.iterrows():
        for tag in str(r["signature"]).split("|"):
            sig_rows.append({"signature": tag, "rise_abs": r["rise_abs"],
                             "peak_pm25": r["peak_pm25"]})
    sig = pd.DataFrame(sig_rows)
    if len(sig):
        sigsum = sig.groupby("signature").agg(
            n=("rise_abs","size"),
            median_rise=("rise_abs","median"),
            median_peak=("peak_pm25","median"),
        ).sort_values("n", ascending=False).reset_index()
    else:
        sigsum = pd.DataFrame()
    sigsum.to_csv(out / "signature_summary.csv", index=False)

    onset = E.groupby("onset_lead_h", dropna=False).agg(
        n=("rise_abs","size"),
        median_rise=("rise_abs","median"),
        median_peak=("peak_pm25","median")
    ).reset_index()
    onset.to_csv(out / "onset_hour_summary.csv", index=False)

    if "country" in E:
        cs = E.groupby("country").agg(
            n_events=("rise_abs","size"),
            median_rise=("rise_abs","median"),
            p90_rise=("rise_abs", lambda x: np.nanpercentile(x,90)),
            median_peak=("peak_pm25","median"),
            median_onset_h=("onset_lead_h","median"),
        ).sort_values("n_events", ascending=False).reset_index()
        cs.to_csv(out / "country_summary.csv", index=False)

    ss = E.groupby(["country","station_id"], dropna=False).agg(
        n_events=("rise_abs","size"),
        median_rise=("rise_abs","median"),
        p90_rise=("rise_abs", lambda x: np.nanpercentile(x,90)),
        max_rise=("rise_abs","max"),
        median_peak=("peak_pm25","median"),
    ).sort_values(["n_events","p90_rise"], ascending=False).reset_index()
    ss.to_csv(out / "station_summary.csv", index=False)

    # Model summaries by rise magnitude.
    model_rows = []
    model_event_rows = []
    for name in pred_runs:
        ac = f"{name}_available"
        mc = f"{name}_mae"
        bc = f"{name}_bias"
        uc = f"{name}_under_at_peak"
        if mc not in E.columns:
            continue
        q = E[E[ac] == True].copy()
        if not len(q):
            continue
        for rb, g in q.groupby("rise_bin"):
            model_rows.append({
                "model": name, "rise_bin": rb, "n": len(g),
                "mae": g[mc].mean(),
                "median_sample_mae": g[mc].median(),
                "bias": g[bc].mean(),
                "median_under_at_peak": g[uc].median() if uc in g else np.nan,
                "under_by_5_at_peak_rate": (
                    (g[uc] >= 5).mean() if uc in g else np.nan
                ),
                "under_by_10_at_peak_rate": (
                    (g[uc] >= 10).mean() if uc in g else np.nan
                ),
            })
        model_event_rows.append({
            "model": name,
            "n_events": len(q),
            "mean_event_mae": q[mc].mean(),
            "median_event_mae": q[mc].median(),
            "mean_event_bias": q[bc].mean(),
            "median_under_at_peak": q[uc].median() if uc in q else np.nan,
        })
    pd.DataFrame(model_rows).to_csv(out / "model_by_rise_bin.csv", index=False)
    pd.DataFrame(model_event_rows).to_csv(out / "model_event_metrics.csv", index=False)

    # Rank events using rise + peak + abruptness, while retaining moderate cases.
    rank = E.copy()
    rank["interesting_score"] = (
        rank["rise_abs"].clip(lower=0)
        + 0.25 * rank["peak_pm25"].clip(lower=0)
        + 2.0 * rank["rise_rate_to_peak"].clip(lower=0)
    )
    rank.sort_values("interesting_score", ascending=False).head(args.top_n).to_csv(
        out / "top_events.csv", index=False
    )

    # Plots.
    if not args.no_plots and plt is not None and len(E):
        plt.figure(figsize=(9,5))
        E["rise_abs"].clip(upper=np.nanpercentile(E["rise_abs"],99.5)).hist(bins=60)
        plt.xlabel("Maximum post-08:00 PM2.5 rise (ug/m3)")
        plt.ylabel("Events")
        plt.title("Distribution of post-issue PM2.5 rises")
        plt.tight_layout()
        plt.savefig(plots / "rise_distribution.png", dpi=160)
        plt.close()

        plt.figure(figsize=(9,5))
        E["onset_lead_h"].dropna().hist(bins=np.arange(0.5,25.6,1))
        plt.xlabel("Onset lead hour after decision")
        plt.ylabel("Events")
        plt.title("When sustained PM2.5 rises begin")
        plt.tight_layout()
        plt.savefig(plots / "onset_lead_distribution.png", dpi=160)
        plt.close()

        plt.figure(figsize=(8,6))
        plt.scatter(E["issue_pm25"], E["peak_pm25"], s=4, alpha=0.2)
        lim = np.nanpercentile(
            np.concatenate([E["issue_pm25"].values, E["peak_pm25"].values]), 99
        )
        plt.plot([0,lim],[0,lim], linewidth=1)
        plt.xlim(0, lim)
        plt.ylim(0, lim)
        plt.xlabel("PM2.5 at issue")
        plt.ylabel("Maximum PM2.5 next 24 h")
        plt.title("Issue concentration vs subsequent peak")
        plt.tight_layout()
        plt.savefig(plots / "issue_vs_peak.png", dpi=160)
        plt.close()

        if "humidity_at_peak" in E:
            q = E[np.isfinite(E["humidity_at_peak"])]
            if len(q):
                plt.figure(figsize=(8,6))
                plt.scatter(q["humidity_at_peak"], q["rise_abs"], s=4, alpha=0.2)
                plt.xlabel("Forecast relative humidity at PM2.5 peak (%)")
                plt.ylabel("PM2.5 rise (ug/m3)")
                plt.title("Rise magnitude vs humidity")
                plt.tight_layout()
                plt.savefig(plots / "rise_vs_humidity.png", dpi=160)
                plt.close()

        if model_rows:
            md = pd.DataFrame(model_rows)
            for name, g in md.groupby("model"):
                plt.figure(figsize=(9,5))
                g = g.copy()
                g["rise_bin"] = pd.Categorical(g["rise_bin"], order, ordered=True)
                g = g.sort_values("rise_bin")
                plt.bar(g["rise_bin"].astype(str), g["mae"])
                plt.xlabel("Observed post-08:00 rise bin (ug/m3)")
                plt.ylabel("MAE (ug/m3)")
                plt.title(f"{name}: error by rise magnitude")
                plt.tight_layout()
                plt.savefig(plots / f"{name}_mae_by_rise.png", dpi=160)
                plt.close()

    metadata = {
        "dataset": str(proc),
        "n_samples_extracted": len(ev),
        "n_rise_events": len(E),
        "event_definition": {
            "min_rise_ug_m3": args.min_rise,
            "min_relative_rise": args.relative_rise,
            "baseline_hours": args.baseline_hours,
            "onset_fraction_of_total_rise": args.onset_fraction,
            "onset_min_absolute_ug_m3": args.onset_min_absolute,
            "sustained_hours": args.sustained_hours,
        },
        "important_limitation": (
            "The processed NPZ contains historical pollutant covariates but not "
            "future PM10/NO2/O3 observations. Therefore pollutant co-rise after "
            "08:00 cannot be established from this file alone. Weather signatures "
            "are based on the future weather forecast available at decision time. "
            "Labels identify signatures/evidence, not proven causes."
        ),
        "runs": {k: v["path"] for k,v in pred_runs.items()},
    }
    with open(out / "metadata.json", "w") as f:
        json.dump(metadata, f, indent=2)

    print("\n" + "="*100)
    print("POST-08:00 RISE SEVERITY")
    print("="*100)
    print(sev.to_string(index=False, float_format=lambda x: f"{x:.3f}"))

    if len(sigsum):
        print("\n" + "="*100)
        print("WEATHER / AQ SIGNATURES (HEURISTIC EVIDENCE, NOT PROVEN CAUSES)")
        print("="*100)
        print(sigsum.head(20).to_string(index=False, float_format=lambda x: f"{x:.3f}"))

    if model_rows:
        md = pd.DataFrame(model_rows)
        print("\n" + "="*100)
        print("MODEL ERROR BY OBSERVED RISE MAGNITUDE")
        print("="*100)
        print(md.to_string(index=False, float_format=lambda x: f"{x:.3f}"))

    print(f"\n[info] diagnostics saved to: {out.resolve()}")
    print("[info] inspect first: severity_summary.csv, signature_summary.csv, "
          "model_by_rise_bin.csv, top_events.csv")
    print("\n[important] Future PM10/NO2/O3 observations are not present in the "
          "processed sample NPZ. A second-stage raw-AQ extractor is needed to "
          "separate smoke/combustion/dust signatures much more confidently.")


if __name__ == "__main__":
    main()
