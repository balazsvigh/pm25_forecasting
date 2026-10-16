#!/usr/bin/env bash
set -euo pipefail

DATASET="datasets_2022_2026/europe_previous_runs_context"
RESULTS="results"

EPOCHS=120
BATCH_SIZE=128
CHANNELS=64
LEVELS=4
KERNEL_SIZE=3
DROPOUT=0.15
LR=0.001

MODES=(
    none
    static
    calendar
    all
)

echo "========================================"
echo "TCN context experiment"
echo "Dataset: $DATASET"
echo "Modes: ${MODES[*]}"
echo "========================================"

for MODE in "${MODES[@]}"; do

    OUT_DIR="${RESULTS}/europe_2022_2026_tcn_${MODE}"

    echo
    echo "========================================"
    echo "STARTING: context-mode = $MODE"
    echo "Output:   $OUT_DIR"
    echo "Time:     $(date)"
    echo "========================================"

    /usr/bin/time -v python train_pm25_tcn.py \
        --dataset-dir "$DATASET" \
        --out-dir "$OUT_DIR" \
        --context-mode "$MODE" \
        --epochs "$EPOCHS" \
        --batch-size "$BATCH_SIZE" \
        --channels "$CHANNELS" \
        --levels "$LEVELS" \
        --kernel-size "$KERNEL_SIZE" \
        --dropout "$DROPOUT" \
        --lr "$LR" \
        2>&1 | tee "${OUT_DIR}_training.log"

    echo
    echo "========================================"
    echo "FINISHED: context-mode = $MODE"
    echo "Time:     $(date)"
    echo "========================================"

done

echo
echo "========================================"
echo "ALL TCN RUNS FINISHED"
echo "Time: $(date)"
echo "========================================"