#!/usr/bin/env python3
"""
Extract DISTINCT station-level PM2.5 episodes from the 08:00 forecast test set.

Why this exists
---------------
Target-level diagnostics count every (station, forecast day, horizon) separately.
A single physical pollution episode can therefore create many "high targets". This
script reconstructs an hourly observed time series for each test station, detects
continuous above-threshold episodes, and then attaches the forecast that was
actually available before the episode began.

Outputs
-------
  episodes.csv
      One row per physical (station, threshold, episode).
  episode_model_metrics.csv
      One row per (episode, model), using the latest 08:00 forecast issued before
      the first threshold crossing and still covering it.
  episode_trajectory.csv
      Hourly observed PM2.5 around every episode (+ optional model predictions).
  episode_counts_by_threshold.csv
      Shows how many target cells collapse to how many physical episodes.
  largest_post_issue_rises.csv
      Episodes ranked by peak rise from the relevant 08:00 issue value.
  plots/episode_*.png
      Trajectories for the largest rises.

Episode definition
------------------
For a threshold T, an episode is a continuous run of observed PM2.5 >= T for one
station. Short gaps of missing/below-threshold observations can optionally be
bridged with --merge-gap-hours (default 1 h). Different thresholds are analyzed
separately.

The "primary forecast" for an episode is the latest forecast issue time satisfying
    issue_time <= first_crossing_time <= issue_time + forecast_horizon.
With the current dataset this is normally the 08:00 forecast on the same day (or
previous day for early-morning events). This avoids pretending the model knew
measurements that happened after forecast issue.

Example
-------
python diagnose_pm25_episodes.py \
    --dataset-dir datasets/europe_previous_runs_context \
    --run xgboost=results/europe_baselines_context_all \
    --run gru_static=results/europe_gru_context_calendar \
    --run tcn_static=results/europe_tcn_context_static \
    --run tcn_none=results/europe_tcn_context_none \
    --out-dir results/pm25_episode_diagnostics \
    --decision-hour 8 \
    --thresholds 15 25 35 50 \
    --top-plots 30
"""

from __future__ import annotations

import argparse
from pathlib import Path
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


def log(msg: str) -> None:
    print(f"[info] {msg}", flush=True)


def parse_run(spec: str):
    if "=" not in spec:
        raise argparse.ArgumentTypeError("--run must be NAME=PATH")
    name, text = spec.split("=", 1)
    pred_key = None
    if "::" in text:
        text, pred_key = text.rsplit("::", 1)
    return name.strip(), Path(text), pred_key


def resolve_npz(path: Path) -> Path:
    return path if path.suffix == ".npz" else path / "test_predictions.npz"


def choose_prediction_key(z, run_name: str, explicit=None) -> str:
    keys = [k for k in z.files if k.startswith("pred_")]
    if explicit:
        if explicit not in z.files:
            raise RuntimeError(f"{explicit!r} missing; prediction keys={keys}")
        return explicit
    if len(keys) == 1:
        return keys[0]
    exact = "pred_" + run_name.lower().replace("-", "_")
    if exact in keys:
        return exact
    if "pred_xgboost" in keys:
        return "pred_xgboost"
    raise RuntimeError(f"{run_name}: ambiguous prediction keys {keys}; use PATH::pred_key")


def mask_key(z) -> str:
    for k in ("y_test_mask", "y_mask_test"):
        if k in z.files:
            return k
    raise RuntimeError("prediction NPZ lacks y_test_mask/y_mask_test")


def load_station_ids(dataset_dir: Path):
    idx = pd.read_csv(dataset_dir / "processed" / "sample_index.csv")
    z = np.load(dataset_dir / "processed" / "samples_all_stations.npz", allow_pickle=False)
    station_idx = z["station_idx"].astype(int)
    if len(idx) != len(station_idx):
        raise RuntimeError("sample_index.csv and samples_all_stations.npz length mismatch")
    if "station_id" in idx.columns:
        tmp = pd.DataFrame({"station_idx": station_idx, "station_id": idx["station_id"].astype(str)})
        nun = tmp.groupby("station_idx").station_id.nunique()
        if (nun > 1).any():
            raise RuntimeError("station_idx maps to multiple station_id values")
        return tmp.drop_duplicates("station_idx").set_index("station_idx").station_id.to_dict()
    return {int(s): str(int(s)) for s in np.unique(station_idx)}


def load_runs(run_specs, decision_hour: int):
    """Load all runs and verify they share the same test truth/alignment."""
    runs = {}
    reference = None
    for spec in run_specs:
        name, path, explicit = parse_run(spec)
        p = resolve_npz(path)
        z = np.load(p, allow_pickle=False)
        for k in ("y_test", "station_idx_test", "t0_test"):
            if k not in z.files:
                raise RuntimeError(f"{p}: missing {k}")
        mk = mask_key(z)
        pk = choose_prediction_key(z, name, explicit)
        y = z["y_test"].astype(np.float32)
        m = z[mk].astype(bool)
        pred = z[pk].astype(np.float32)
        s = z["station_idx_test"].astype(int)
        t0 = pd.DatetimeIndex(pd.to_datetime(z["t0_test"]))
        if y.shape != pred.shape or y.shape != m.shape:
            raise RuntimeError(f"{name}: shape mismatch y={y.shape}, pred={pred.shape}, mask={m.shape}")
        keep = t0.hour == decision_hour
        y, m, pred, s, t0 = y[keep], m[keep], pred[keep], s[keep], t0[keep]
        sig = (y.shape, tuple(s[:20]), tuple(t0[:20]), int(m.sum()))
        if reference is None:
            reference = (y.copy(), m.copy(), s.copy(), t0.copy(), sig)
        else:
            ry, rm, rs, rt, _ = reference
            if y.shape != ry.shape or not np.array_equal(s, rs) or not np.array_equal(t0.asi8, rt.asi8):
                raise RuntimeError(f"{name}: test samples do not align with first run")
            # Truth should be identical wherever valid.
            common = m & rm & np.isfinite(y) & np.isfinite(ry)
            if common.any() and not np.allclose(y[common], ry[common], atol=1e-4, rtol=1e-5):
                raise RuntimeError(f"{name}: y_test differs from first run")
        runs[name] = {"pred": pred, "mask": m, "station": s, "t0": t0, "pred_key": pk}
        log(f"{name}: {len(t0):,} forecasts at {decision_hour:02d}:00, prediction={pk}")
    if reference is None:
        raise RuntimeError("No runs loaded")
    return runs, reference[:4]


def reconstruct_observations(y, mask, station, t0):
    """Deduplicate overlapping forecast targets into one observed hourly series."""
    rows = []
    n, h = y.shape
    for j in range(h):
        good = mask[:, j] & np.isfinite(y[:, j])
        if not good.any():
            continue
        rows.append(pd.DataFrame({
            "station_idx": station[good],
            "time": t0[good] + pd.to_timedelta(j + 1, unit="h"),
            "pm25": y[good, j].astype(float),
        }))
    obs = pd.concat(rows, ignore_index=True)
    # Overlapping forecast windows should contain the same truth. Median is robust
    # to tiny serialization differences; spread is checked and reported.
    spread = obs.groupby(["station_idx", "time"]).pm25.agg(lambda x: float(x.max() - x.min()))
    max_spread = float(spread.max()) if len(spread) else 0.0
    if max_spread > 1e-3:
        log(f"WARNING: overlapping truth copies differ; max spread={max_spread:.6g}")
    obs = obs.groupby(["station_idx", "time"], as_index=False).pm25.median()
    return obs.sort_values(["station_idx", "time"]).reset_index(drop=True)


def build_prediction_table(runs):
    rows = []
    for model, r in runs.items():
        pred, m, s, t0 = r["pred"], r["mask"], r["station"], r["t0"]
        for j in range(pred.shape[1]):
            good = m[:, j] & np.isfinite(pred[:, j])
            if not good.any():
                continue
            rows.append(pd.DataFrame({
                "model": model,
                "station_idx": s[good],
                "issue_time": t0[good],
                "target_time": t0[good] + pd.to_timedelta(j + 1, unit="h"),
                "horizon_h": j + 1,
                "pred_pm25": pred[good, j].astype(float),
            }))
    return pd.concat(rows, ignore_index=True)


def detect_episodes(obs, thresholds, merge_gap_hours: int, station_ids):
    episodes = []
    eid = 0
    gap_limit = pd.Timedelta(hours=merge_gap_hours + 1)

    for station_idx, sg in obs.groupby("station_idx", sort=False):
        sg = sg.sort_values("time").reset_index(drop=True)
        for thr in thresholds:
            high = sg[sg.pm25 >= thr].copy()
            if high.empty:
                continue
            # New episode when high observations are farther apart than allowed.
            new = high.time.diff().isna() | (high.time.diff() > gap_limit)
            high["grp"] = new.cumsum()
            for _, hg in high.groupby("grp", sort=False):
                start = hg.time.iloc[0]
                end = hg.time.iloc[-1]
                # Include all observations between first and last high point so a
                # bridged one-hour dip/missing value is represented in trajectory.
                win = sg[(sg.time >= start) & (sg.time <= end)]
                peak_i = win.pm25.idxmax()
                peak_time = sg.loc[peak_i, "time"]
                peak = float(sg.loc[peak_i, "pm25"])
                sid = station_ids.get(int(station_idx), str(int(station_idx)))
                country = sid[:2] if len(sid) >= 2 and sid[:2].isalpha() else ""
                eid += 1
                episodes.append({
                    "episode_id": eid,
                    "threshold": float(thr),
                    "station_idx": int(station_idx),
                    "station_id": sid,
                    "country": country,
                    "start_time": start,
                    "end_time": end,
                    "duration_h": int((end - start) / pd.Timedelta(hours=1)) + 1,
                    "n_observed_hours": int(len(win)),
                    "n_high_hours": int((win.pm25 >= thr).sum()),
                    "first_crossing_time": start,
                    "peak_time": peak_time,
                    "peak_pm25": peak,
                    "mean_pm25_during_episode": float(win.pm25.mean()),
                })
    return pd.DataFrame(episodes)


def attach_primary_forecasts(episodes, obs, preds, decision_hour: int):
    """Attach latest pre-crossing forecast and quantify post-issue rise."""
    out = []
    obs_lookup = obs.set_index(["station_idx", "time"]).pm25

    # Candidate issue times are present in prediction table. We use model-independent
    # issue times by dropping model duplicates.
    issues = preds[["station_idx", "issue_time"]].drop_duplicates()

    for e in episodes.itertuples(index=False):
        cand = issues[
            (issues.station_idx == e.station_idx) &
            (issues.issue_time <= e.first_crossing_time) &
            (issues.issue_time + pd.Timedelta(hours=24) >= e.first_crossing_time)
        ]
        if cand.empty:
            issue_time = pd.NaT
        else:
            issue_time = cand.issue_time.max()

        base = e._asdict()
        base["primary_issue_time"] = issue_time
        base["primary_issue_hour"] = issue_time.hour if pd.notna(issue_time) else np.nan
        if pd.notna(issue_time):
            try:
                issue_pm = float(obs_lookup.loc[(e.station_idx, issue_time)])
            except KeyError:
                # y_test starts at +1 h, so 08:00 itself may not be reconstructed.
                # Use the nearest observed value strictly before issue only as a
                # fallback and mark its timestamp.
                prev = obs[(obs.station_idx == e.station_idx) & (obs.time <= issue_time)].tail(1)
                issue_pm = float(prev.pm25.iloc[0]) if len(prev) else np.nan
                issue_obs_time = prev.time.iloc[0] if len(prev) else pd.NaT
            else:
                issue_obs_time = issue_time
        else:
            issue_pm, issue_obs_time = np.nan, pd.NaT

        base["issue_pm25"] = issue_pm
        base["issue_pm25_observation_time"] = issue_obs_time
        base["crossing_delay_h"] = (
            (e.first_crossing_time - issue_time) / pd.Timedelta(hours=1)
            if pd.notna(issue_time) else np.nan
        )
        base["peak_delay_h"] = (
            (e.peak_time - issue_time) / pd.Timedelta(hours=1)
            if pd.notna(issue_time) else np.nan
        )
        base["rise_issue_to_threshold_crossing"] = float(e.threshold - issue_pm) if np.isfinite(issue_pm) else np.nan
        base["rise_issue_to_peak"] = float(e.peak_pm25 - issue_pm) if np.isfinite(issue_pm) else np.nan
        base["mean_rise_rate_to_crossing"] = (
            (e.threshold - issue_pm) / base["crossing_delay_h"]
            if np.isfinite(issue_pm) and base["crossing_delay_h"] > 0 else np.nan
        )
        base["mean_rise_rate_to_peak"] = (
            (e.peak_pm25 - issue_pm) / base["peak_delay_h"]
            if np.isfinite(issue_pm) and base["peak_delay_h"] > 0 else np.nan
        )
        base["post_issue_onset"] = bool(
            pd.notna(issue_time) and np.isfinite(issue_pm) and
            issue_pm < e.threshold and e.first_crossing_time > issue_time
        )
        out.append(base)
    return pd.DataFrame(out)


def attach_model_metrics(episodes, preds):
    rows = []
    for e in episodes.itertuples(index=False):
        if pd.isna(e.primary_issue_time):
            continue
        q = preds[
            (preds.station_idx == e.station_idx) &
            (preds.issue_time == e.primary_issue_time)
        ]
        for model, mg in q.groupby("model", sort=False):
            def pred_at(t):
                x = mg[mg.target_time == t]
                return float(x.pred_pm25.iloc[0]) if len(x) else np.nan
            pc = pred_at(e.first_crossing_time)
            pp = pred_at(e.peak_time)
            rows.append({
                "episode_id": e.episode_id,
                "threshold": e.threshold,
                "station_idx": e.station_idx,
                "station_id": e.station_id,
                "country": e.country,
                "model": model,
                "issue_time": e.primary_issue_time,
                "issue_pm25": e.issue_pm25,
                "first_crossing_time": e.first_crossing_time,
                "crossing_horizon_h": e.crossing_delay_h,
                "pred_at_crossing": pc,
                "crossing_error": pc - e.threshold if np.isfinite(pc) else np.nan,
                "detected_at_crossing": bool(pc >= e.threshold) if np.isfinite(pc) else False,
                "peak_time": e.peak_time,
                "peak_horizon_h": e.peak_delay_h,
                "true_peak_pm25": e.peak_pm25,
                "pred_at_peak": pp,
                "peak_error": pp - e.peak_pm25 if np.isfinite(pp) else np.nan,
                "peak_abs_error": abs(pp - e.peak_pm25) if np.isfinite(pp) else np.nan,
                "under_peak_by_5": bool(pp <= e.peak_pm25 - 5) if np.isfinite(pp) else False,
                "under_peak_by_10": bool(pp <= e.peak_pm25 - 10) if np.isfinite(pp) else False,
            })
    return pd.DataFrame(rows)


def make_trajectory(episodes, obs, preds, context_before_h: int, context_after_h: int):
    chunks = []
    for e in episodes.itertuples(index=False):
        lo = e.start_time - pd.Timedelta(hours=context_before_h)
        hi = e.end_time + pd.Timedelta(hours=context_after_h)
        q = obs[(obs.station_idx == e.station_idx) & (obs.time >= lo) & (obs.time <= hi)].copy()
        if q.empty:
            continue
        q["episode_id"] = e.episode_id
        q["threshold"] = e.threshold
        q["station_id"] = e.station_id
        q["country"] = e.country
        q["hours_from_crossing"] = (q.time - e.first_crossing_time) / pd.Timedelta(hours=1)
        q["is_high"] = q.pm25 >= e.threshold
        q["primary_issue_time"] = e.primary_issue_time
        if pd.notna(e.primary_issue_time):
            pq = preds[(preds.station_idx == e.station_idx) & (preds.issue_time == e.primary_issue_time)]
            wide = pq.pivot_table(index="target_time", columns="model", values="pred_pm25", aggfunc="first")
            wide.columns = [f"pred_{c}" for c in wide.columns]
            q = q.merge(wide, how="left", left_on="time", right_index=True)
        chunks.append(q)
    return pd.concat(chunks, ignore_index=True) if chunks else pd.DataFrame()


def target_cell_counts(y, mask, station, t0, thresholds):
    rows = []
    for thr in thresholds:
        high = mask & np.isfinite(y) & (y >= thr)
        rows.append({"threshold": float(thr), "high_target_cells": int(high.sum())})
    return pd.DataFrame(rows)


def plot_top_episodes(episodes, traj, model_metrics, out_dir: Path, top_n: int):
    pdir = out_dir / "plots"
    pdir.mkdir(exist_ok=True)
    rank = episodes[episodes.post_issue_onset].sort_values("rise_issue_to_peak", ascending=False).head(top_n)
    for e in rank.itertuples(index=False):
        q = traj[traj.episode_id == e.episode_id].sort_values("time")
        if q.empty:
            continue
        fig, ax = plt.subplots(figsize=(11, 5.5))
        ax.plot(q.time, q.pm25, marker="o", label="observed")
        pred_cols = [c for c in q.columns if c.startswith("pred_")]
        for c in pred_cols:
            ax.plot(q.time, q[c], marker=".", label=c[5:])
        ax.axhline(e.threshold, linestyle="--", label=f"threshold {e.threshold:g}")
        if pd.notna(e.primary_issue_time):
            ax.axvline(e.primary_issue_time, linestyle=":", label="forecast issue")
        ax.axvline(e.first_crossing_time, linestyle="--", label="first crossing")
        ax.set_title(
            f"Episode {e.episode_id} | {e.station_id} | peak {e.peak_pm25:.1f} | "
            f"post-issue rise {e.rise_issue_to_peak:.1f} µg/m³"
        )
        ax.set_ylabel("PM2.5 (µg/m³)")
        ax.set_xlabel("time")
        ax.grid(True, alpha=.25)
        ax.legend(ncol=2)
        fig.autofmt_xdate()
        fig.tight_layout()
        fig.savefig(pdir / f"episode_{int(e.episode_id):05d}_thr{e.threshold:g}_{e.station_id}.png", dpi=150)
        plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset-dir", type=Path, required=True)
    ap.add_argument("--run", action="append", required=True,
                    help="NAME=run_dir or NAME=file.npz, optionally ::pred_key")
    ap.add_argument("--out-dir", type=Path, default=Path("results/pm25_episode_diagnostics"))
    ap.add_argument("--decision-hour", type=int, default=8)
    ap.add_argument("--thresholds", nargs="+", type=float, default=[15, 25, 35, 50])
    ap.add_argument("--merge-gap-hours", type=int, default=1,
                    help="bridge this many hours between high observations in one episode")
    ap.add_argument("--context-before-hours", type=int, default=24)
    ap.add_argument("--context-after-hours", type=int, default=12)
    ap.add_argument("--top-plots", type=int, default=30)
    args = ap.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    station_ids = load_station_ids(args.dataset_dir)
    runs, (y, mask, station, t0) = load_runs(args.run, args.decision_hour)

    obs = reconstruct_observations(y, mask, station, t0)
    preds = build_prediction_table(runs)
    log(f"reconstructed {len(obs):,} unique station-hours of observed PM2.5")

    episodes = detect_episodes(obs, args.thresholds, args.merge_gap_hours, station_ids)
    if episodes.empty:
        raise RuntimeError("No episodes found")
    episodes = attach_primary_forecasts(episodes, obs, preds, args.decision_hour)
    model_metrics = attach_model_metrics(episodes, preds)
    traj = make_trajectory(
        episodes, obs, preds, args.context_before_hours, args.context_after_hours
    )

    counts = target_cell_counts(y, mask, station, t0, args.thresholds)
    ep_counts = episodes.groupby("threshold", as_index=False).agg(
        physical_episodes=("episode_id", "size"),
        post_issue_episodes=("post_issue_onset", "sum"),
        median_duration_h=("duration_h", "median"),
        median_peak_pm25=("peak_pm25", "median"),
        median_rise_issue_to_peak=("rise_issue_to_peak", "median"),
        p90_rise_issue_to_peak=("rise_issue_to_peak", lambda x: x.quantile(.90)),
        max_rise_issue_to_peak=("rise_issue_to_peak", "max"),
    )
    counts = counts.merge(ep_counts, on="threshold", how="left")
    counts["target_cells_per_physical_episode"] = counts.high_target_cells / counts.physical_episodes
    counts["post_issue_episode_fraction"] = counts.post_issue_episodes / counts.physical_episodes

    largest = episodes.sort_values("rise_issue_to_peak", ascending=False).copy()

    episodes.to_csv(args.out_dir / "episodes.csv", index=False)
    model_metrics.to_csv(args.out_dir / "episode_model_metrics.csv", index=False)
    traj.to_csv(args.out_dir / "episode_trajectory.csv", index=False)
    counts.to_csv(args.out_dir / "episode_counts_by_threshold.csv", index=False)
    largest.to_csv(args.out_dir / "largest_post_issue_rises.csv", index=False)

    if not model_metrics.empty:
        summary = model_metrics.groupby(["model", "threshold"], as_index=False).agg(
            n_episodes=("episode_id", "size"),
            crossing_recall=("detected_at_crossing", "mean"),
            peak_mae=("peak_abs_error", "mean"),
            mean_peak_error=("peak_error", "mean"),
            under_peak_by_5_rate=("under_peak_by_5", "mean"),
            under_peak_by_10_rate=("under_peak_by_10", "mean"),
        )
        summary.to_csv(args.out_dir / "model_episode_summary.csv", index=False)
    else:
        summary = pd.DataFrame()

    plot_top_episodes(episodes, traj, model_metrics, args.out_dir, args.top_plots)

    config = {
        "decision_hour": args.decision_hour,
        "thresholds": args.thresholds,
        "merge_gap_hours": args.merge_gap_hours,
        "context_before_hours": args.context_before_hours,
        "context_after_hours": args.context_after_hours,
        "runs": args.run,
        "episode_definition": "continuous observed PM2.5 >= threshold, with optional short-gap bridging",
        "primary_forecast_definition": "latest issue <= first crossing <= issue + 24 h",
    }
    (args.out_dir / "episode_extraction_config.json").write_text(json.dumps(config, indent=2))

    print("\n" + "=" * 118)
    print("TARGET CELLS -> DISTINCT PHYSICAL EPISODES")
    print("=" * 118)
    print(counts.to_string(index=False, float_format=lambda x: f"{x:.3f}"))

    print("\n" + "=" * 118)
    print("LARGEST POST-ISSUE RISES (top 30)")
    print("=" * 118)
    cols = [
        "episode_id", "threshold", "country", "station_id", "primary_issue_time",
        "issue_pm25", "first_crossing_time", "crossing_delay_h", "peak_time",
        "peak_pm25", "rise_issue_to_peak", "mean_rise_rate_to_peak", "duration_h",
        "post_issue_onset",
    ]
    print(largest[cols].head(30).to_string(index=False, float_format=lambda x: f"{x:.3f}"))

    if not summary.empty:
        print("\n" + "=" * 118)
        print("MODEL PERFORMANCE BY PHYSICAL EPISODE")
        print("=" * 118)
        print(summary.to_string(index=False, float_format=lambda x: f"{x:.4f}"))

    print()
    log(f"saved episode extraction to: {args.out_dir.resolve()}")


if __name__ == "__main__":
    main()
