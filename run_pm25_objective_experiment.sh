#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
PM25_EXEC="${PM25_PYTHON:-$PWD/.venv_pm25/bin/python}"
MODE="${1:---check}"
PREPARED="${2:-results/objective_experiment_prepared_20261010}"
RUN_ROOT="${3:-results/objective_experiment_runs_20261010}"
if [[ "$MODE" != --check && "$MODE" != --run ]]; then
    echo 'Usage: bash run_pm25_objective_experiment.sh [--check|--run] [prepared-dir] [new-run-root]' >&2
    exit 1
fi
if [[ -e "$RUN_ROOT" ]]; then echo "Run root exists: $RUN_ROOT" >&2; exit 1; fi
"$PM25_EXEC" - "$PREPARED" <<'PY'
import json,sys,pathlib,hashlib
root=pathlib.Path(sys.argv[1]);m=json.loads((root/'manifest.json').read_text())
if m['smoke_only'] or not m['prepared']:raise SystemExit('Not a full prepared experiment')
for e in m['provenance']:
    p=pathlib.Path(e['path']);s=p.stat()
    if s.st_size!=e['bytes'] or s.st_mtime_ns!=e['mtime_ns']:raise SystemExit('Prepared input changed: '+str(p))
    if 'sha256' in e and hashlib.sha256(p.read_bytes()).hexdigest()!=e['sha256']:raise SystemExit('Prepared input hash changed: '+str(p))
a=json.loads((root/'protocol.json').read_text())
if a['arms']!={'baseline':1.0,'weighted':2.0} or a['target_threshold']!=25:raise SystemExit('Unexpected objectives')
print('Prepared inputs verified; paired seed42, development only, no confirmation inference.')
PY
if [[ "$MODE" == --check ]]; then
    echo "Ready: use --run to start the two full GPU development runs into $RUN_ROOT"
    exit 0
fi
"$PM25_EXEC" - <<'PY'
import torch
if not torch.cuda.is_available():raise SystemExit('CUDA unavailable; full CPU runs are disabled')
print(torch.__version__,torch.cuda.get_device_name(),torch.cuda.get_device_capability())
print((torch.ones(2,2,device='cuda')@torch.ones(2,2,device='cuda')).cpu())
PY
mkdir "$RUN_ROOT"
for ARM in baseline weighted; do
    WEIGHT=1
    if [[ "$ARM" == weighted ]]; then WEIGHT=2; fi
    /usr/bin/time -v "$PM25_EXEC" train_pm25_tcn.py \
        --dataset-dir datasets_2022_2026/europe_previous_runs_context \
        --split-file "$PREPARED/split.json" --out-dir "$RUN_ROOT/$ARM" --fresh-output \
        --require-cuda --development-only --validation-diagnostics \
        --context-mode static --forecast-inputs full --loss huber --huber-delta 1 \
        --elevated-threshold 25 --elevated-weight "$WEIGHT" \
        --epochs 120 --batch-size 128 --channels 64 --levels 4 --kernel-size 3 \
        --dropout 0.15 --lr 0.001 --seed 42 --num-workers 0 \
        2>&1 | tee "$RUN_ROOT/${ARM}_training.log"
done
"$PM25_EXEC" compare_pm25_objective_experiment.py --prepared-dir "$PREPARED" \
    --runs-dir "$RUN_ROOT" --out-dir "$RUN_ROOT/comparison"
