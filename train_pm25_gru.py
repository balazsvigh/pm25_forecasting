#!/usr/bin/env python3
"""
GRU PM2.5 forecaster for the masked Previous-Runs dataset.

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
- history GRU encoder over 48 h
- station embedding + optional static station/location context
- future-weather GRU decoder over 24 h with optional target-hour calendar context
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
python train_pm25_gru.py \
    --dataset-dir datasets/hu_previous_runs \
    --out-dir results/gru \
    --epochs 120 \
    --batch-size 128 \
    --hidden-size 96 \
    --num-layers 2 \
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


def load_dataset(dataset_dir: Path):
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
    optional = ["X_static_context", "X_calendar_fc"]
    d = {k: z[k] for k in required}
    for k in optional:
        if k in z.files:
            d[k] = z[k]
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


def fit_scaler(X, M, rows):
    Xr = X[rows]
    Mr = M[rows].astype(bool)
    F = X.shape[-1]
    mean = np.zeros(F, np.float32)
    std = np.ones(F, np.float32)
    count = np.zeros(F, np.int64)

    for f in range(F):
        good = Mr[..., f] & np.isfinite(Xr[..., f])
        vals = Xr[..., f][good]
        count[f] = len(vals)
        if len(vals):
            mean[f] = np.mean(vals)
            sd = np.std(vals)
            std[f] = sd if sd > 1e-8 else 1.0

    return mean, std, count


def normalize(X, mean, std):
    Z = (X - mean.reshape(1, 1, -1)) / std.reshape(1, 1, -1)
    Z = np.where(np.isfinite(Z), Z, 0.0)
    return Z.astype(np.float32)


def fit_static_scaler(X, rows):
    """Fit per-column static-context scaling on TRAIN samples only."""
    if X is None or X.shape[1] == 0:
        return np.zeros(0, np.float32), np.ones(0, np.float32)

    Xr = X[rows].astype(np.float64, copy=False)
    mean = np.nanmean(Xr, axis=0)
    std = np.nanstd(Xr, axis=0)
    mean = np.where(np.isfinite(mean), mean, 0.0)
    std = np.where(np.isfinite(std) & (std > 1e-8), std, 1.0)
    return mean.astype(np.float32), std.astype(np.float32)


def normalize_static(X, mean, std):
    if X is None or X.shape[1] == 0:
        return np.zeros((0 if X is None else len(X), 0), dtype=np.float32)
    Z = (X - mean.reshape(1, -1)) / std.reshape(1, -1)
    return np.where(np.isfinite(Z), Z, 0.0).astype(np.float32)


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
    def __init__(
        self, hist, hist_mask, fc, fc_mask, station_idx, cal,
        static_ctx, calendar_fc, y, y_mask,
    ):
        self.hist = torch.from_numpy(hist)
        self.hist_mask = torch.from_numpy(hist_mask.astype(np.float32))
        self.fc = torch.from_numpy(fc)
        self.fc_mask = torch.from_numpy(fc_mask.astype(np.float32))
        self.station_idx = torch.from_numpy(station_idx.astype(np.int64))
        self.cal = torch.from_numpy(cal.astype(np.float32))
        self.static_ctx = torch.from_numpy(static_ctx.astype(np.float32))
        self.calendar_fc = torch.from_numpy(calendar_fc.astype(np.float32))
        self.y = torch.from_numpy(y.astype(np.float32))
        self.y_mask = torch.from_numpy(y_mask.astype(np.float32))

    def __len__(self):
        return len(self.y)

    def __getitem__(self, i):
        return (
            self.hist[i], self.hist_mask[i],
            self.fc[i], self.fc_mask[i],
            self.station_idx[i], self.cal[i],
            self.static_ctx[i], self.calendar_fc[i],
            self.y[i], self.y_mask[i],
        )


class PM25GRU(nn.Module):
    def __init__(
        self,
        n_stations,
        hist_features=10,
        fc_features=6,
        static_context_dim=0,
        calendar_fc_dim=0,
        hidden_size=96,
        num_layers=2,
        station_emb_dim=8,
        dropout=0.15,
    ):
        super().__init__()
        self.hidden_size = hidden_size
        self.num_layers = num_layers
        self.static_context_dim = static_context_dim
        self.calendar_fc_dim = calendar_fc_dim

        hist_in = hist_features * 2
        # Decoder receives weather + weather mask + target-hour calendar context.
        fc_in = fc_features * 2 + calendar_fc_dim

        self.station_emb = nn.Embedding(n_stations, station_emb_dim)

        self.hist_gru = nn.GRU(
            input_size=hist_in,
            hidden_size=hidden_size,
            num_layers=num_layers,
            batch_first=True,
            dropout=dropout if num_layers > 1 else 0.0,
        )

        # Keep the legacy four decision-time calendar features so context-mode
        # none reproduces the old architecture exactly. Static metadata is
        # appended only when requested.
        context_dim = hidden_size + station_emb_dim + 4 + static_context_dim
        self.context_to_h = nn.Sequential(
            nn.Linear(context_dim, hidden_size * num_layers),
            nn.Tanh(),
        )

        self.fc_gru = nn.GRU(
            input_size=fc_in,
            hidden_size=hidden_size,
            num_layers=num_layers,
            batch_first=True,
            dropout=dropout if num_layers > 1 else 0.0,
        )

        self.head = nn.Sequential(
            nn.LayerNorm(hidden_size),
            nn.Linear(hidden_size, hidden_size // 2),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_size // 2, 1),
        )

    def forward(
        self, hist, hist_mask, fc, fc_mask, station_idx, cal,
        static_ctx, calendar_fc,
    ):
        hist_in = torch.cat([hist, hist_mask], dim=-1)
        _, h_hist = self.hist_gru(hist_in)
        hist_context = h_hist[-1]

        emb = self.station_emb(station_idx)
        context = torch.cat([hist_context, emb, cal, static_ctx], dim=-1)

        h0 = self.context_to_h(context)
        h0 = h0.view(-1, self.num_layers, self.hidden_size).transpose(0, 1).contiguous()

        fc_in = torch.cat([fc, fc_mask, calendar_fc], dim=-1)
        dec, _ = self.fc_gru(fc_in, h0)

        return self.head(dec).squeeze(-1)


def masked_loss(pred, y, mask, kind="huber", huber_delta=1.0):
    good = (mask > 0.5) & torch.isfinite(y)
    if not torch.any(good):
        return pred.sum() * 0.0

    p = pred[good]
    t = y[good]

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
    p.add_argument("--out-dir", default="results/gru")

    p.add_argument("--train-frac", type=float, default=0.70)
    p.add_argument("--val-frac", type=float, default=0.15)

    p.add_argument("--epochs", type=int, default=120)
    p.add_argument("--batch-size", type=int, default=128)
    p.add_argument("--hidden-size", type=int, default=96)
    p.add_argument("--num-layers", type=int, default=2)
    p.add_argument("--station-emb-dim", type=int, default=8)
    p.add_argument("--dropout", type=float, default=0.15)
    p.add_argument(
        "--context-mode",
        choices=["none", "calendar", "static", "all"],
        default="all",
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
    p.add_argument("--seed", type=int, default=42)

    return p.parse_args()


def main():
    args = parse_args()
    seed_everything(args.seed)

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    _, d, idx = load_dataset(Path(args.dataset_dir))

    Xh = d["X_hist"].astype(np.float32)
    Xhm = d["X_hist_mask"].astype(np.float32)
    Xf = d["X_weather_fc"].astype(np.float32)
    Xfm = d["X_weather_fc_mask"].astype(np.float32)
    y = d["y"].astype(np.float32)
    ym = d["y_mask"].astype(np.float32)
    station_idx = d["station_idx"].astype(np.int64)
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

    raw_static = (
        d["X_static_context"].astype(np.float32)
        if use_static else np.zeros((len(y), 0), dtype=np.float32)
    )
    calendar_fc_ctx = (
        d["X_calendar_fc"].astype(np.float32)
        if use_calendar else np.zeros((len(y), y.shape[1], 0), dtype=np.float32)
    )

    if raw_static.shape[0] != len(y):
        raise RuntimeError(f"X_static_context shape mismatch: {raw_static.shape}")
    if calendar_fc_ctx.shape[:2] != y.shape:
        raise RuntimeError(f"X_calendar_fc shape mismatch: {calendar_fc_ctx.shape} vs y={y.shape}")

    tr, va, te, split_meta = chronological_split(
        idx, args.train_frac, args.val_frac
    )
    (out / "split.json").write_text(json.dumps(split_meta, indent=2))

    hm, hs, hc = fit_scaler(Xh, Xhm, tr)
    fm, fs, fc = fit_scaler(Xf, Xfm, tr)

    Xh_z = normalize(Xh, hm, hs)
    Xf_z = normalize(Xf, fm, fs)
    cal = calendar_features(t0)

    static_mean, static_std = fit_static_scaler(raw_static, tr)
    static_ctx = normalize_static(raw_static, static_mean, static_std)

    scaler_meta = {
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
    (out / "scalers.json").write_text(json.dumps(scaler_meta, indent=2))

    def make_loader(rows, shuffle):
        ds = PMDataset(
            Xh_z[rows], Xhm[rows],
            Xf_z[rows], Xfm[rows],
            station_idx[rows], cal[rows],
            static_ctx[rows], calendar_fc_ctx[rows],
            y[rows], ym[rows],
        )
        return DataLoader(
            ds,
            batch_size=args.batch_size,
            shuffle=shuffle,
            num_workers=args.num_workers,
            pin_memory=torch.cuda.is_available(),
        )

    tr_loader = make_loader(tr, True)
    va_loader = make_loader(va, False)
    te_loader = make_loader(te, False)

    n_stations = int(station_idx.max()) + 1
    model = PM25GRU(
        n_stations=n_stations,
        static_context_dim=static_ctx.shape[1],
        calendar_fc_dim=calendar_fc_ctx.shape[2],
        hidden_size=args.hidden_size,
        num_layers=args.num_layers,
        station_emb_dim=args.station_emb_dim,
        dropout=args.dropout,
    )

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model.to(device)

    log(f"device        : {device}")
    log(f"context mode  : {args.context_mode}")
    log(f"static ctx    : {static_ctx.shape}")
    log(f"calendar ctx  : {calendar_fc_ctx.shape}")
    log(f"train samples : {int(tr.sum()):,}")
    log(f"val samples   : {int(va.sum()):,}")
    log(f"test samples  : {int(te.sum()):,}")
    log(f"parameters    : {sum(p.numel() for p in model.parameters()):,}")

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
            loss = masked_loss(
                pred, yy, ymask,
                kind=args.loss,
                huber_delta=args.huber_delta,
            )
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), args.grad_clip)
            opt.step()

            total += float(loss.detach().cpu())
            n_batches += 1

        train_loss = total / max(1, n_batches)

        pva, yva, mva, _ = predict(model, va_loader, device)
        val_met = metrics(yva, pva, mva)
        val_mae = val_met["mae"]
        scheduler.step(val_mae)

        lr = opt.param_groups[0]["lr"]
        history.append({
            "epoch": epoch,
            "train_loss": train_loss,
            "val_mae": val_mae,
            "val_rmse": val_met["rmse"],
            "lr": lr,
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
        torch.load(out / "best_model.pt", map_location=device)
    )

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
        pred_gru=pte,
        station_idx_test=ste,
        t0_test=t0[te],
    )

    summary = {
        "context_mode": args.context_mode,
        "static_context_dim": int(static_ctx.shape[1]),
        "calendar_context_dim": int(calendar_fc_ctx.shape[2]),
        "best_epoch": best_epoch,
        "best_val_mae": best_val,
        "test": test_met,
        "train_seconds": train_seconds,
        "device": str(device),
        "config": vars(args),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2))

    print()
    print("GRU TEST RESULTS")
    print(f"MAE       : {test_met['mae']:.6f}")
    print(f"RMSE      : {test_met['rmse']:.6f}")
    print(f"Median AE : {test_met['median_absolute_error']:.6f}")
    print(f"N         : {test_met['n']:,}")
    print(f"Best epoch: {best_epoch}")
    print()
    log(f"saved to: {out.resolve()}")


if __name__ == "__main__":
    main()
