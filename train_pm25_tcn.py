#!/usr/bin/env python3
"""
TCN PM2.5 forecaster for the masked Previous-Runs dataset.

Inputs
------
History:
    X_hist              [N, 48, 10]
    X_hist_mask         [N, 48, 10]

Future weather:
    X_weather_fc        [N, 24, 6]
    X_weather_fc_mask   [N, 24, 6]

Targets:
    y                   [N, 24]
    y_mask              [N, 24]

Model
-----
- causal dilated TCN encoder over 48 h history
- station embedding + optional static station/location context
- causal dilated future TCN over 24 h weather/context
- one PM2.5 prediction per future hour
- masked Huber loss (or masked MAE)

Missing values
--------------
- feature normalization is fitted on TRAIN observed values only
- remaining NaNs become 0 after normalization
- observation masks are concatenated to the input channels
- targets are never imputed
- y_mask controls loss and metrics

Split
-----
Chronological by UNIQUE decision timestamp, shared across stations.

Typical run
-----------
python train_pm25_tcn.py \
    --dataset-dir datasets/europe_previous_runs_context \
    --out-dir results/europe_tcn_context_static \
    --context-mode static \
    --epochs 120 \
    --batch-size 128 \
    --channels 64 \
    --levels 4 \
    --kernel-size 3 \
    --dropout 0.15 \
    --lr 0.001
"""

from __future__ import annotations

import argparse
import json
import math
import random
import time
from pathlib import Path

import numpy as np
import pandas as pd

import torch
from torch import nn
from torch.utils.data import Dataset, DataLoader


HIST_FEATURES = [
    "pm2_5", "pm10", "no2", "o3",
    "temperature_2m", "relative_humidity_2m", "pressure_msl",
    "precipitation", "wind_u_10m", "wind_v_10m",
]

FC_FEATURES = [
    "temperature_2m_fc", "relative_humidity_2m_fc", "pressure_msl_fc",
    "precipitation_fc", "wind_u_10m_fc", "wind_v_10m_fc",
]


def log(msg):
    print(f"[info] {msg}", flush=True)


def seed_everything(seed: int):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def load_dataset(dataset_dir: Path, context_mode: str = "none"):
    p = dataset_dir / "processed"
    z = np.load(p / "samples_all_stations.npz", allow_pickle=False)
    idx = pd.read_csv(p / "sample_index.csv")

    required = [
        "X_hist", "X_hist_mask",
        "X_weather_fc", "X_weather_fc_mask",
        "y", "y_mask", "station_idx", "t0",
    ]
    for k in required:
        if k not in z.files:
            raise RuntimeError(f"Missing NPZ array {k}; available={z.files}")

    # Context arrays are optional so --context-mode none still works on the
    # original dataset. The context-augmented dataset contains both.
    # LOW-RAM: only materialize context arrays actually requested.  With a
    # compressed NPZ, accessing z[k] decompresses that whole member into RAM.
    d = {k: z[k] for k in required}
    if context_mode in {"static", "all"} and "X_static_context" in z.files:
        d["X_static_context"] = z["X_static_context"]
    if context_mode in {"calendar", "all"} and "X_calendar_fc" in z.files:
        d["X_calendar_fc"] = z["X_calendar_fc"]
    idx = idx.copy()
    idx["decision_time"] = pd.to_datetime(d["t0"])

    if len(idx) != len(d["y"]):
        raise RuntimeError("sample_index.csv length does not match NPZ")

    return p, d, idx


def chronological_split(index, train_frac=0.70, val_frac=0.15):
    times = np.array(sorted(pd.unique(index["decision_time"])))
    n = len(times)
    n_train = max(1, int(math.floor(n * train_frac)))
    n_val = max(1, int(math.floor(n * val_frac)))
    if n_train + n_val >= n:
        n_val = max(1, n - n_train - 1)

    tr_times = set(times[:n_train])
    va_times = set(times[n_train:n_train+n_val])
    te_times = set(times[n_train+n_val:])

    arr = index["decision_time"].to_numpy()
    tr = np.array([x in tr_times for x in arr], dtype=bool)
    va = np.array([x in va_times for x in arr], dtype=bool)
    te = np.array([x in te_times for x in arr], dtype=bool)

    meta = {
        "train_start": str(times[0]),
        "train_end": str(times[n_train-1]),
        "val_start": str(times[n_train]),
        "val_end": str(times[n_train+n_val-1]),
        "test_start": str(times[n_train+n_val]),
        "test_end": str(times[-1]),
        "train_samples": int(tr.sum()),
        "val_samples": int(va.sum()),
        "test_samples": int(te.sum()),
    }
    return tr, va, te, meta


def saved_split(index, path):
    """Reuse explicit issue-time boundaries; reject changed cohort counts."""
    meta = json.loads(Path(path).read_text())
    times = index['decision_time'].to_numpy()
    masks = []
    for name in ('train', 'val', 'test'):
        mask = (times >= np.datetime64(meta[name + '_start'])) & (times <= np.datetime64(meta[name + '_end']))
        if int(mask.sum()) != meta[name + '_samples'] or not mask.any():
            raise ValueError(f'Saved {name} split count mismatch or empty split')
        masks.append(mask)
    if not np.all(np.sum(masks, axis=0) == 1):
        raise ValueError('Saved split must assign every sample exactly once')
    return *masks, meta


def forecast_ablation(values, mask, mode):
    """Keep six channels for a matched architecture; disable five in one arm."""
    if mode == 'full':
        return values, mask
    if mode != 'temperature_only' or values.shape[-1] != len(FC_FEATURES):
        raise ValueError('Invalid forecast ablation or feature count')
    values, mask = values.copy(), mask.copy()
    values[..., 1:] = np.nan
    mask[..., 1:] = 0
    return values, mask


def _row_indices(rows):
    """Return integer row indices without copying any dataset tensor."""
    rows = np.asarray(rows)
    return np.flatnonzero(rows) if rows.dtype == bool else rows.astype(np.int64, copy=False)


def fit_scaler(X, M, rows, chunk_size=4096):
    """LOW-RAM train-only scaler using chunked sufficient statistics."""
    ridx = _row_indices(rows)
    F = X.shape[-1]
    count = np.zeros(F, np.int64)
    sums = np.zeros(F, np.float64)
    sums2 = np.zeros(F, np.float64)

    for a in range(0, len(ridx), chunk_size):
        rr = ridx[a:a + chunk_size]
        xb = X[rr]
        mb = M[rr] > 0.5
        for f in range(F):
            good = mb[..., f] & np.isfinite(xb[..., f])
            if np.any(good):
                vals = xb[..., f][good].astype(np.float64, copy=False)
                count[f] += vals.size
                sums[f] += vals.sum(dtype=np.float64)
                sums2[f] += np.square(vals).sum(dtype=np.float64)

    mean = np.zeros(F, np.float32)
    std = np.ones(F, np.float32)
    for f in range(F):
        if count[f]:
            mu = sums[f] / count[f]
            var = max(0.0, sums2[f] / count[f] - mu * mu)
            mean[f] = mu
            sd = math.sqrt(var)
            std[f] = sd if sd > 1e-8 else 1.0
    return mean, std, count


def fit_static_scaler(X, rows, chunk_size=16384):
    """LOW-RAM static scaler fitted on train rows only."""
    if X is None or X.shape[1] == 0:
        return np.zeros(0, np.float32), np.ones(0, np.float32)
    ridx = _row_indices(rows)
    F = X.shape[1]
    count = np.zeros(F, np.int64)
    sums = np.zeros(F, np.float64)
    sums2 = np.zeros(F, np.float64)
    for a in range(0, len(ridx), chunk_size):
        xb = X[ridx[a:a + chunk_size]].astype(np.float64, copy=False)
        good = np.isfinite(xb)
        count += good.sum(axis=0)
        safe = np.where(good, xb, 0.0)
        sums += safe.sum(axis=0)
        sums2 += np.square(safe).sum(axis=0)
    mean = np.zeros(F, np.float32)
    std = np.ones(F, np.float32)
    nz = count > 0
    mu = np.zeros(F, np.float64)
    mu[nz] = sums[nz] / count[nz]
    var = np.zeros(F, np.float64)
    var[nz] = np.maximum(0.0, sums2[nz] / count[nz] - mu[nz] ** 2)
    mean[:] = mu.astype(np.float32)
    sd = np.sqrt(var)
    std[:] = np.where(nz & (sd > 1e-8), sd, 1.0).astype(np.float32)
    return mean, std


def calendar_features(t0):
    dt = pd.to_datetime(t0)
    doy = np.asarray(dt.dayofyear, np.float32)
    hour = np.asarray(dt.hour, np.float32)
    return np.column_stack([
        np.sin(2*np.pi*doy/365.25),
        np.cos(2*np.pi*doy/365.25),
        np.sin(2*np.pi*hour/24.0),
        np.cos(2*np.pi*hour/24.0),
    ]).astype(np.float32)


class PMDataset(Dataset):
    """Index-view dataset: no train/val/test tensor copies; normalize per item."""
    def __init__(
        self, rows, hist, hist_mask, fc, fc_mask, station_idx, cal,
        static_ctx, calendar_fc, y, y_mask,
        hist_mean, hist_std, fc_mean, fc_std, static_mean, static_std,
    ):
        self.rows = _row_indices(rows)
        self.hist = hist
        self.hist_mask = hist_mask
        self.fc = fc
        self.fc_mask = fc_mask
        self.station_idx = station_idx
        self.cal = cal
        self.static_ctx = static_ctx
        self.calendar_fc = calendar_fc
        self.y = y
        self.y_mask = y_mask
        self.hist_mean = hist_mean.reshape(1, -1)
        self.hist_std = hist_std.reshape(1, -1)
        self.fc_mean = fc_mean.reshape(1, -1)
        self.fc_std = fc_std.reshape(1, -1)
        self.static_mean = static_mean
        self.static_std = static_std

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        r = int(self.rows[i])

        # Only the current sample is copied/normalized, not an entire split.
        hist = np.asarray(self.hist[r], dtype=np.float32)
        hm = np.asarray(self.hist_mask[r], dtype=np.float32)
        fc = np.asarray(self.fc[r], dtype=np.float32)
        fm = np.asarray(self.fc_mask[r], dtype=np.float32)

        hist = (hist - self.hist_mean) / self.hist_std
        fc = (fc - self.fc_mean) / self.fc_std
        hist = np.nan_to_num(hist, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32, copy=False)
        fc = np.nan_to_num(fc, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32, copy=False)

        if self.static_ctx is not None and self.static_ctx.shape[1]:
            static = np.asarray(self.static_ctx[r], dtype=np.float32)
            static = (static - self.static_mean) / self.static_std
            static = np.nan_to_num(static, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32, copy=False)
        else:
            static = np.empty((0,), dtype=np.float32)

        if self.calendar_fc is not None:
            calendar = np.asarray(self.calendar_fc[r], dtype=np.float32)
        else:
            calendar = np.empty((self.y.shape[1], 0), dtype=np.float32)

        return (
            torch.from_numpy(hist), torch.from_numpy(hm),
            torch.from_numpy(fc), torch.from_numpy(fm),
            torch.tensor(int(self.station_idx[r]), dtype=torch.long),
            torch.from_numpy(np.asarray(self.cal[r], dtype=np.float32)),
            torch.from_numpy(static), torch.from_numpy(calendar),
            torch.from_numpy(np.asarray(self.y[r], dtype=np.float32)),
            torch.from_numpy(np.asarray(self.y_mask[r], dtype=np.float32)),
        )


class CausalConv1d(nn.Module):
    """1-D convolution with left-only padding, preserving sequence length."""
    def __init__(self, in_channels, out_channels, kernel_size, dilation=1):
        super().__init__()
        self.left_padding = (kernel_size - 1) * dilation
        self.conv = nn.Conv1d(
            in_channels, out_channels, kernel_size,
            dilation=dilation, padding=0,
        )

    def forward(self, x):
        if self.left_padding:
            x = torch.nn.functional.pad(x, (self.left_padding, 0))
        return self.conv(x)


class TCNResidualBlock(nn.Module):
    def __init__(self, in_channels, out_channels, kernel_size, dilation, dropout):
        super().__init__()
        self.conv1 = CausalConv1d(in_channels, out_channels, kernel_size, dilation)
        self.norm1 = nn.GroupNorm(1, out_channels)
        self.conv2 = CausalConv1d(out_channels, out_channels, kernel_size, dilation)
        self.norm2 = nn.GroupNorm(1, out_channels)
        self.act = nn.ReLU()
        self.drop = nn.Dropout(dropout)
        self.skip = (
            nn.Conv1d(in_channels, out_channels, kernel_size=1)
            if in_channels != out_channels else nn.Identity()
        )

    def forward(self, x):
        residual = self.skip(x)
        z = self.drop(self.act(self.norm1(self.conv1(x))))
        z = self.drop(self.act(self.norm2(self.conv2(z))))
        return self.act(z + residual)


class TCNStack(nn.Module):
    def __init__(self, in_channels, channels, levels, kernel_size, dropout):
        super().__init__()
        blocks = []
        c = in_channels
        for level in range(levels):
            blocks.append(TCNResidualBlock(
                c, channels, kernel_size,
                dilation=2 ** level,
                dropout=dropout,
            ))
            c = channels
        self.net = nn.Sequential(*blocks)

    def forward(self, x):
        return self.net(x)


class PM25TCN(nn.Module):
    def __init__(
        self,
        n_stations,
        hist_features=10,
        fc_features=6,
        static_context_dim=0,
        calendar_fc_dim=0,
        channels=64,
        levels=4,
        kernel_size=3,
        station_emb_dim=8,
        dropout=0.15,
    ):
        super().__init__()
        if levels < 1:
            raise ValueError("levels must be >= 1")
        if kernel_size < 2:
            raise ValueError("kernel-size must be >= 2")

        self.station_emb = nn.Embedding(n_stations, station_emb_dim)

        self.hist_tcn = TCNStack(
            hist_features * 2,
            channels,
            levels,
            kernel_size,
            dropout,
        )

        context_dim = channels + station_emb_dim + 4 + static_context_dim
        self.context_proj = nn.Sequential(
            nn.Linear(context_dim, channels),
            nn.ReLU(),
            nn.Dropout(dropout),
        )

        future_in = fc_features * 2 + calendar_fc_dim + channels
        self.future_tcn = TCNStack(
            future_in,
            channels,
            levels,
            kernel_size,
            dropout,
        )

        mid = max(16, channels // 2)
        self.head = nn.Sequential(
            nn.Conv1d(channels, mid, 1),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Conv1d(mid, 1, 1),
        )

    def forward(
        self, hist, hist_mask, fc, fc_mask, station_idx, cal,
        static_ctx, calendar_fc,
    ):
        h = torch.cat([hist, hist_mask], dim=-1).transpose(1, 2)
        h = self.hist_tcn(h)
        hist_context = h[:, :, -1]

        emb = self.station_emb(station_idx)
        context = torch.cat([hist_context, emb, cal, static_ctx], dim=-1)
        context = self.context_proj(context)

        context_seq = context.unsqueeze(1).expand(-1, fc.shape[1], -1)
        f = torch.cat([fc, fc_mask, calendar_fc, context_seq], dim=-1)
        f = f.transpose(1, 2)
        f = self.future_tcn(f)

        return self.head(f).squeeze(1)


def masked_loss(pred, y, mask, kind="huber", huber_delta=1.0,
                elevated_threshold=25.0, elevated_weight=1.0):
    good = (mask > 0.5) & torch.isfinite(y)
    if not torch.any(good):
        return pred.sum() * 0.0

    p = pred[good]
    t = y[good]

    if elevated_weight != 1.0:
        if kind != 'huber' or not math.isfinite(elevated_weight) or elevated_weight < 1:
            raise ValueError('Elevated weighting requires Huber and finite weight >=1')
        weights = torch.where(t >= elevated_threshold, elevated_weight, 1.0)
        losses = torch.nn.functional.huber_loss(p, t, reduction='none', delta=huber_delta)
        return torch.sum(weights * losses) / torch.sum(weights)

    if kind == "mae":
        return torch.mean(torch.abs(p - t))

    return torch.nn.functional.huber_loss(
        p, t, reduction="mean", delta=huber_delta
    )


@torch.no_grad()
def predict(model, loader, device):
    model.eval()
    preds, ys, masks, stations = [], [], [], []

    for batch in loader:
        hist, hm, fc, fm, sid, cal, static_ctx, calendar_fc, y, ym = batch
        hist, hm = hist.to(device), hm.to(device)
        fc, fm = fc.to(device), fm.to(device)
        sid, cal = sid.to(device), cal.to(device)
        static_ctx = static_ctx.to(device)
        calendar_fc = calendar_fc.to(device)

        p = model(hist, hm, fc, fm, sid, cal, static_ctx, calendar_fc)

        preds.append(p.cpu().numpy())
        ys.append(y.numpy())
        masks.append(ym.numpy())
        stations.append(sid.cpu().numpy())

    return (
        np.concatenate(preds),
        np.concatenate(ys),
        np.concatenate(masks),
        np.concatenate(stations),
    )


def metrics(y, pred, mask):
    good = mask.astype(bool) & np.isfinite(y) & np.isfinite(pred)
    e = pred[good] - y[good]
    return {
        "mae": float(np.mean(np.abs(e))),
        "rmse": float(np.sqrt(np.mean(e**2))),
        "median_absolute_error": float(np.median(np.abs(e))),
        "n": int(good.sum()),
    }


def horizon_metrics(y, pred, mask):
    rows = []
    for h in range(y.shape[1]):
        m = metrics(y[:, h:h+1], pred[:, h:h+1], mask[:, h:h+1])
        rows.append({"horizon_h": h+1, **m})
    return pd.DataFrame(rows)


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--dataset-dir", default="datasets/hu_previous_runs")
    p.add_argument("--out-dir", default="results/tcn")

    p.add_argument("--train-frac", type=float, default=0.70)
    p.add_argument("--val-frac", type=float, default=0.15)
    p.add_argument('--split-file', help='JSON issue-time boundaries and exact counts; overrides fractions')
    p.add_argument('--forecast-inputs', choices=['full', 'temperature_only'], default='full',
                   help='Future forecast ablation only; history remains unchanged')
    p.add_argument('--require-cuda', action='store_true', help='Fail instead of falling back to CPU')

    p.add_argument("--epochs", type=int, default=120)
    p.add_argument("--batch-size", type=int, default=128)
    p.add_argument("--channels", type=int, default=64)
    p.add_argument("--levels", type=int, default=4)
    p.add_argument("--kernel-size", type=int, default=3)
    p.add_argument("--station-emb-dim", type=int, default=8)
    p.add_argument("--dropout", type=float, default=0.15)
    p.add_argument(
        "--context-mode",
        choices=["none", "calendar", "static", "all"],
        default="static",
        help=(
            "Context ablation: none=legacy model, calendar=target-hour calendar only, "
            "static=station/location metadata only, all=both."
        ),
    )

    p.add_argument("--lr", type=float, default=1e-3)
    p.add_argument("--weight-decay", type=float, default=1e-4)
    p.add_argument("--grad-clip", type=float, default=1.0)
    p.add_argument("--patience", type=int, default=15)
    p.add_argument("--num-workers", type=int, default=0)

    p.add_argument("--loss", choices=["huber", "mae"], default="huber")
    p.add_argument("--huber-delta", type=float, default=1.0)
    p.add_argument('--elevated-threshold', type=float, default=25.0)
    p.add_argument('--elevated-weight', type=float, default=1.0, help='Target loss weight at/above threshold; default preserves the original loss')
    p.add_argument('--validation-diagnostics', action='store_true', help='Persist seasonal, elevated and retrospective rise metrics every epoch')
    p.add_argument('--development-only', action='store_true', help='Save selected validation predictions and skip test inference entirely')
    p.add_argument('--fresh-output', action='store_true', help='Reject an existing output directory')
    p.add_argument("--seed", type=int, default=42)
    p.add_argument(
        "--eval-only", action="store_true",
        help="Skip training, load best_model.pt from --out-dir, and run test evaluation only.",
    )

    return p.parse_args()


def main():
    args = parse_args()
    if not math.isfinite(args.elevated_weight) or args.elevated_weight < 1 or not math.isfinite(args.elevated_threshold):
        raise ValueError('Invalid elevated loss parameters')
    if args.elevated_weight != 1 and args.loss != 'huber':
        raise ValueError('Elevated weighting is supported for Huber only')
    if args.require_cuda and not torch.cuda.is_available():
        raise RuntimeError('--require-cuda: CUDA is unavailable; activate a compatible GPU environment')
    if args.eval_only and (Path(args.out_dir) / 'summary.json').exists():
        saved = json.loads((Path(args.out_dir) / 'summary.json').read_text())
        if saved.get('config', {}).get('forecast_inputs', 'full') != args.forecast_inputs:
            raise ValueError('Evaluation forecast inputs differ from saved training config')
    seed_everything(args.seed)

    out = Path(args.out_dir)
    if args.fresh_output and out.exists():
        raise ValueError('Output already exists; choose a new experiment path')
    out.mkdir(parents=True, exist_ok=True)

    _, d, idx = load_dataset(Path(args.dataset_dir), args.context_mode)

    Xh = d["X_hist"].astype(np.float32, copy=False)
    Xhm = d["X_hist_mask"].astype(np.float32, copy=False)
    Xf = d["X_weather_fc"].astype(np.float32, copy=False)
    Xfm = d["X_weather_fc_mask"].astype(np.float32, copy=False)
    Xf, Xfm = forecast_ablation(Xf, Xfm, args.forecast_inputs)
    # Drop the original forecast arrays when the ablation created copies.
    d.pop('X_weather_fc')
    d.pop('X_weather_fc_mask')
    y = d["y"].astype(np.float32, copy=False)
    ym = d["y_mask"].astype(np.float32, copy=False)
    station_idx = d["station_idx"].astype(np.int64, copy=False)
    t0 = d["t0"]

    use_static = args.context_mode in {"static", "all"}
    use_calendar = args.context_mode in {"calendar", "all"}

    if use_static and "X_static_context" not in d:
        raise RuntimeError(
            "--context-mode requires X_static_context, but it is missing. "
            "Run add_pm25_context_features.py first."
        )
    if use_calendar and "X_calendar_fc" not in d:
        raise RuntimeError(
            "--context-mode requires X_calendar_fc, but it is missing. "
            "Run add_pm25_context_features.py first."
        )

    raw_static = d["X_static_context"].astype(np.float32, copy=False) if use_static else None
    calendar_fc_ctx = d["X_calendar_fc"].astype(np.float32, copy=False) if use_calendar else None

    if raw_static is not None and raw_static.shape[0] != len(y):
        raise RuntimeError(f"X_static_context shape mismatch: {raw_static.shape}")
    if calendar_fc_ctx is not None and calendar_fc_ctx.shape[:2] != y.shape:
        raise RuntimeError(f"X_calendar_fc shape mismatch: {calendar_fc_ctx.shape} vs y={y.shape}")

    static_dim = 0 if raw_static is None else raw_static.shape[1]
    calendar_dim = 0 if calendar_fc_ctx is None else calendar_fc_ctx.shape[2]

    if args.split_file:
        tr, va, te, split_meta = saved_split(idx, args.split_file)
    else:
        tr, va, te, split_meta = chronological_split(idx, args.train_frac, args.val_frac)
    if not args.eval_only:
        (out / "split.json").write_text(json.dumps(split_meta, indent=2))

    if args.eval_only:
        scaler_path = out / "scalers.json"
        if not scaler_path.exists():
            raise FileNotFoundError(f"--eval-only requires {scaler_path}")
        scaler_meta = json.loads(scaler_path.read_text())
        hm = np.array([scaler_meta["history"][f]["mean"] for f in HIST_FEATURES], dtype=np.float32)
        hs = np.array([scaler_meta["history"][f]["std"] for f in HIST_FEATURES], dtype=np.float32)
        hc = np.array([scaler_meta["history"][f].get("observed_train_values", 0) for f in HIST_FEATURES], dtype=np.int64)
        fm = np.array([scaler_meta["forecast"][f]["mean"] for f in FC_FEATURES], dtype=np.float32)
        fs = np.array([scaler_meta["forecast"][f]["std"] for f in FC_FEATURES], dtype=np.float32)
        fc = np.array([scaler_meta["forecast"][f].get("observed_train_values", 0) for f in FC_FEATURES], dtype=np.int64)
    else:
        hm, hs, hc = fit_scaler(Xh, Xhm, tr)
        fm, fs, fc = fit_scaler(Xf, Xfm, tr)

    # LOW-RAM: do NOT create normalized copies of the complete dataset.
    # Normalization is performed per sample in PMDataset.__getitem__.
    cal = calendar_features(t0)

    if args.eval_only:
        sm = scaler_meta.get("static_context", {})
        static_mean = np.asarray(sm.get("mean", []), dtype=np.float32)
        static_std = np.asarray(sm.get("std", []), dtype=np.float32)
        if use_static and len(static_mean) != static_dim:
            raise RuntimeError(
                f"Saved static scaler has {len(static_mean)} features but current context has {static_dim}"
            )
    else:
        static_mean, static_std = fit_static_scaler(raw_static, tr)

    scaler_meta_new = {
        "history": {
            HIST_FEATURES[i]: {
                "mean": float(hm[i]),
                "std": float(hs[i]),
                "observed_train_values": int(hc[i]),
            }
            for i in range(len(HIST_FEATURES))
        },
        "forecast": {
            FC_FEATURES[i]: {
                "mean": float(fm[i]),
                "std": float(fs[i]),
                "observed_train_values": int(fc[i]),
            }
            for i in range(len(FC_FEATURES))
        },
        "static_context": {
            "mean": static_mean.tolist(),
            "std": static_std.tolist(),
            "enabled": use_static,
        },
    }
    if not args.eval_only:
        (out / "scalers.json").write_text(json.dumps(scaler_meta_new, indent=2))

    def make_loader(rows, shuffle):
        ds = PMDataset(
            rows,
            Xh, Xhm, Xf, Xfm,
            station_idx, cal,
            raw_static, calendar_fc_ctx,
            y, ym,
            hm, hs, fm, fs, static_mean, static_std,
        )
        return DataLoader(
            ds,
            batch_size=args.batch_size,
            shuffle=shuffle,
            num_workers=args.num_workers,
            pin_memory=torch.cuda.is_available(),
        )

    tr_loader = None if args.eval_only else make_loader(tr, True)
    va_loader = make_loader(va, False) if (not args.eval_only or args.validation_diagnostics or args.development_only) else None
    te_loader = make_loader(te, False)

    n_stations = int(station_idx.max()) + 1
    model = PM25TCN(
        n_stations=n_stations,
        static_context_dim=static_dim,
        calendar_fc_dim=calendar_dim,
        channels=args.channels,
        levels=args.levels,
        kernel_size=args.kernel_size,
        station_emb_dim=args.station_emb_dim,
        dropout=args.dropout,
    )

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model.to(device)

    log(f"device        : {device}")
    log(f"context mode  : {args.context_mode}")
    log(f"forecast inputs: {args.forecast_inputs}")
    log(f"static ctx    : ({len(y)}, {static_dim})")
    log(f"calendar ctx  : ({len(y)}, {y.shape[1]}, {calendar_dim})")
    log(f"train samples : {int(tr.sum()):,}")
    log(f"val samples   : {int(va.sum()):,}")
    log(f"test samples  : {int(te.sum()):,}")
    receptive_field = 1 + 2 * (args.kernel_size - 1) * sum(2**i for i in range(args.levels))
    log(f"channels      : {args.channels}")
    log(f"levels        : {args.levels}")
    log(f"kernel size   : {args.kernel_size}")
    log(f"receptive fld : {receptive_field} steps")
    log(f"parameters    : {sum(p.numel() for p in model.parameters()):,}")

    best_val = None
    best_epoch = None
    train_seconds = 0.0
    if args.validation_diagnostics or args.development_only:
        from audit_pm25_expanded import last_observed
        from pm25_objective_metrics import validation_diagnostics
        val_baseline, val_baseline_age = last_observed(Xh[va, :, 0], Xhm[va, :, 0])

    if args.eval_only:
        ckpt = out / "best_model.pt"
        if not ckpt.exists():
            raise FileNotFoundError(f"--eval-only requires {ckpt}")
        log(f"eval only     : loading {ckpt}")
    else:
        opt = torch.optim.AdamW(
            model.parameters(),
            lr=args.lr,
            weight_decay=args.weight_decay,
        )
        scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
            opt, mode="min", factor=0.5, patience=5
        )
        best_val = float("inf")
        best_epoch = -1
        patience_left = args.patience
        history = []
        t_start = time.perf_counter()

        for epoch in range(1, args.epochs + 1):
            model.train()
            total = 0.0
            n_batches = 0
            for batch in tr_loader:
                hist, hmask, fcast, fmask, sid, c, static_b, calendar_b, yy, ymask = batch
                hist = hist.to(device, non_blocking=True)
                hmask = hmask.to(device, non_blocking=True)
                fcast = fcast.to(device, non_blocking=True)
                fmask = fmask.to(device, non_blocking=True)
                sid = sid.to(device, non_blocking=True)
                c = c.to(device, non_blocking=True)
                static_b = static_b.to(device, non_blocking=True)
                calendar_b = calendar_b.to(device, non_blocking=True)
                yy = yy.to(device, non_blocking=True)
                ymask = ymask.to(device, non_blocking=True)

                opt.zero_grad(set_to_none=True)
                pred = model(hist, hmask, fcast, fmask, sid, c, static_b, calendar_b)
                loss = masked_loss(pred, yy, ymask, kind=args.loss, huber_delta=args.huber_delta,
                                   elevated_threshold=args.elevated_threshold, elevated_weight=args.elevated_weight)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), args.grad_clip)
                opt.step()
                total += float(loss.detach().cpu())
                n_batches += 1

            train_loss = total / max(1, n_batches)
            pva, yva, mva, _ = predict(model, va_loader, device)
            val_met = metrics(yva, pva, mva)
            val_mae = val_met["mae"]
            if args.validation_diagnostics:
                diagnostic = validation_diagnostics(yva, pva, mva, t0[va], val_baseline)
                diagnostic.insert(0, 'epoch', epoch)
                diagnostic.to_csv(out / 'epoch_validation_metrics.csv', mode='a', index=False, header=(epoch == 1))
            scheduler.step(val_mae)
            lr = opt.param_groups[0]["lr"]
            history.append({
                "epoch": epoch, "train_loss": train_loss,
                "val_mae": val_mae, "val_rmse": val_met["rmse"], "lr": lr,
            })
            log(
                f"epoch {epoch:03d} | train_loss={train_loss:.4f} | "
                f"val_mae={val_mae:.4f} | val_rmse={val_met['rmse']:.4f} | lr={lr:.2e}"
            )
            if val_mae < best_val - 1e-4:
                best_val = val_mae
                best_epoch = epoch
                patience_left = args.patience
                torch.save(model.state_dict(), out / "best_model.pt")
            else:
                patience_left -= 1
                if patience_left <= 0:
                    log(f"early stopping at epoch {epoch}")
                    break

        train_seconds = time.perf_counter() - t_start
        pd.DataFrame(history).to_csv(out / "training_history.csv", index=False)

    model.load_state_dict(
        torch.load(out / "best_model.pt", map_location=device, weights_only=True)
    )

    if args.validation_diagnostics or args.development_only:
        pva, yva, mva, sva = predict(model, va_loader, device)
        validation_diagnostics(yva, pva, mva, t0[va], val_baseline).to_csv(out / 'selected_validation_metrics.csv', index=False)
        np.savez_compressed(out / 'validation_predictions.npz', y_val=yva, y_val_mask=mva,
                            pred_tcn=pva, station_idx_val=sva, t0_val=t0[va],
                            issue_pm25=val_baseline, issue_age_hours=val_baseline_age)
        if args.development_only:
            summary = {'model': 'tcn', 'context_mode': args.context_mode,
                       'static_context_dim': static_dim, 'calendar_context_dim': calendar_dim,
                       'parameters': sum(p.numel() for p in model.parameters()),
                       'best_epoch': best_epoch, 'best_val_mae': best_val,
                       'validation': metrics(yva, pva, mva), 'test': None,
                       'test_evaluated': False, 'train_seconds': train_seconds,
                       'device': str(device), 'config': vars(args)}
            (out / 'summary.json').write_text(json.dumps(summary, indent=2))
            log(f'development complete; saved to: {out.resolve()}')
            return

    pte, yte, mte, ste = predict(model, te_loader, device)
    test_met = metrics(yte, pte, mte)
    hdf = horizon_metrics(yte, pte, mte)
    hdf.to_csv(out / "metrics_by_horizon.csv", index=False)

    test_rows = idx.loc[te].reset_index(drop=True)
    if "station_id" in test_rows.columns:
        labels = test_rows["station_id"].astype(str).to_numpy()
    else:
        labels = ste.astype(str)

    station_rows = []
    for sid in sorted(pd.unique(labels)):
        r = labels == sid
        m = metrics(yte[r], pte[r], mte[r])
        station_rows.append({"station_id": sid, **m})
    pd.DataFrame(station_rows).to_csv(out / "metrics_by_station.csv", index=False)

    np.savez_compressed(
        out / "test_predictions.npz",
        y_test=yte,
        y_test_mask=mte,
        pred_tcn=pte,
        station_idx_test=ste,
        t0_test=t0[te],
    )

    summary = {
        "model": "tcn",
        "context_mode": args.context_mode,
        "channels": args.channels,
        "levels": args.levels,
        "kernel_size": args.kernel_size,
        "receptive_field_steps": receptive_field,
        "parameters": int(sum(p.numel() for p in model.parameters())),
        "static_context_dim": int(static_dim),
        "calendar_context_dim": int(calendar_dim),
        "best_epoch": best_epoch,
        "best_val_mae": best_val,
        "test": test_met,
        "train_seconds": train_seconds,
        "device": str(device),
        "config": vars(args),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2))

    print()
    print("TCN TEST RESULTS")
    print(f"MAE       : {test_met['mae']:.6f}")
    print(f"RMSE      : {test_met['rmse']:.6f}")
    print(f"Median AE : {test_met['median_absolute_error']:.6f}")
    print(f"N         : {test_met['n']:,}")
    print(f"Best epoch: {best_epoch if best_epoch is not None else 'unknown (eval-only checkpoint)'}")
    print()
    log(f"saved to: {out.resolve()}")


if __name__ == "__main__":
    main()
