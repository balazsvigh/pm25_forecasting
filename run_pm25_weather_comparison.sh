#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
PYTHON="${PM25_PYTHON:-$PWD/.venv_pm25/bin/python}"
DATASET="${1:-datasets_experiments/weather_complete_20261008}"
RUN_ROOT="${2:-results/weather_comparison_20261008}"
"$PYTHON" - <<'PY'
import torch
if not torch.cuda.is_available():
    raise SystemExit('CUDA unavailable: use a compatible GPU environment. Full CPU runs are not enabled by this launcher.')
print(torch.__version__, torch.cuda.get_device_name(), torch.cuda.get_device_capability())
print((torch.ones(2,2,device='cuda') @ torch.ones(2,2,device='cuda')).cpu())
PY
# Validate everything before creating outputs; never overwrite a prior run root.
if [[ -e "$RUN_ROOT" ]]; then
    echo "Run root exists: $RUN_ROOT. Choose a new path." >&2
    exit 1
fi
if [[ ! -f "$DATASET/processed/cohort_manifest.json" ]]; then
    echo "Missing prepared cohort: $DATASET" >&2
    exit 1
fi
"$PYTHON" - "$DATASET" <<'PY'
import json,sys,pathlib
p=pathlib.Path(sys.argv[1])/'processed'
if json.loads((p/'cohort_manifest.json').read_text())['smoke_only']:
    raise SystemExit('Full training launcher refuses smoke-test datasets')
PY
mkdir -p "$RUN_ROOT"
for MODE in temperature_only full; do
    /usr/bin/time -v "$PYTHON" train_pm25_tcn.py \
        --dataset-dir "$DATASET" --split-file "$DATASET/processed/split.json" \
        --out-dir "$RUN_ROOT/$MODE" --forecast-inputs "$MODE" --require-cuda \
        --context-mode static --epochs 120 --batch-size 128 --channels 64 \
        --levels 4 --kernel-size 3 --dropout 0.15 --lr 0.001 --seed 42 \
        2>&1 | tee "$RUN_ROOT/${MODE}_training.log"
done
"$PYTHON" compare_pm25_weather_inputs.py --dataset-dir "$DATASET" \
    --runs-dir "$RUN_ROOT" --out-dir "$RUN_ROOT/comparison"
