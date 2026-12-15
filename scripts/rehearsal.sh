#!/usr/bin/env bash
# Hackathon-day rehearsal: new synthetic year (seed 7) in a different file layout, run through
# the same commands we will use on the day, scored once at the end.
# Needs PostgreSQL. Uses its own database and folders; the main run's files are not touched.
#   DATABASE_URL=postgresql://postgres:postgres@localhost:5432/rehearsal scripts/rehearsal.sh
set -euo pipefail
WORK=${WORK:-/tmp/rehearsal}
export DATASET=datasets/example_kaggle_style.json SPLIT_MODE=auto
export DATA_DIR=$WORK/data MODEL_DIR=$WORK/models REPORTS_DIR=$WORK/reports PREDICTIONS_DIR=$WORK/predictions
export SPLIT_MANIFEST=$WORK/split_manifest.json PYTHONPATH=src
mkdir -p "$WORK"

python -m delivery.rehearsal "$WORK/files" 7                    # evening before: files arrive
python -m delivery.cli check "$WORK/files/history.csv" | head -40  # 09:45: does the config fit?
python -m delivery.cli ingest "$WORK/files/history.csv"         # map, clean, split, seal holdout
python -m delivery.cli db                                       # schema, load, indexes, SQL features
python -m delivery.cli train                                    # compare, tune, refit
python -m delivery.cli evaluate                                 # score our own holdout once
python -m delivery.cli predict-file "$WORK/files/test.csv"      # 17:00: unlabelled test release
python -m delivery.cli score-file "$WORK/predictions/test_predictions.csv" "$WORK/files/test_labels.csv" \
  | tee "$WORK/score.json"
# Keep the evidence with the repo (small JSON files only).
mkdir -p reports/rehearsal
cp "$WORK/score.json" "$WORK/reports/test_metrics.json" "$WORK/reports/model_comparison.json" \
   "$WORK/split_manifest.json" reports/rehearsal/
