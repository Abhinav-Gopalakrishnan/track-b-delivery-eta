"""One entry point for every pipeline step.

    python -m delivery.cli all                      # synthetic data end to end
    python -m delivery.cli ingest dev.csv [more.csv] # organiser data instead of synthetic
    python -m delivery.cli check dev.csv            # dry run of a dataset config, no database
    python -m delivery.cli predict-file test.csv    # predictions file for the unlabelled test set
    python -m delivery.cli score                    # re-score the committed holdout predictions
    python -m delivery.cli score-file preds.csv labels.csv  # score any predictions file
    python -m delivery.cli serve                    # API on :8000

Which files and columns are used is set by DATASET (see datasets/README.md).
"""

from __future__ import annotations

import argparse
import json
import sys

import pandas as pd

from delivery.logs import get_logger

log = get_logger("delivery.cli")


def step_data(_: list[str]) -> None:
    from delivery import generate, prepare, split

    generate.main()
    prepare.main()
    split.main()


def step_ingest(files: list[str]) -> None:
    from delivery import prepare, split

    if not files:
        raise SystemExit("usage: python -m delivery.cli ingest <history_or_dev.csv> [more.csv ...]")
    prepare.main(files)
    split.main()


def step_check(files: list[str]) -> None:
    from delivery.clean import clean_orders
    from delivery.dataset import load_config, standardise

    cfg = load_config()
    for path in files:
        raw = pd.read_csv(path, low_memory=False, nrows=200_000)
        canonical = standardise(raw, cfg).drop(columns="source_id")
        clean, rejected = clean_orders(canonical, cfg["allowed"], require_target=False)
        print(f"\n== {path}: {len(raw)} rows read, {len(clean)} valid, {len(rejected)} rejected")
        print(rejected["reject_reason"].value_counts().to_string() if len(rejected) else "(no rejects)")
        print("\nmissing values after mapping:")
        print(clean.isna().sum().to_string())
        print("\nfirst rows:")
        print(clean.head(3).T.to_string())


def step_db(_: list[str]) -> None:
    from delivery import load

    load.main()


def step_train(_: list[str]) -> None:
    from delivery import train

    train.main()


def step_evaluate(_: list[str]) -> None:
    from delivery import evaluate

    evaluate.main()


def step_score(_: list[str]) -> None:
    from delivery.config import settings
    from delivery.evaluate import PRED_FILE, score

    meta = json.loads((settings.model_dir / "metadata.json").read_text())
    preds = pd.read_csv(settings.predictions_dir / PRED_FILE)
    labels = pd.read_csv(settings.data_dir / "sealed" / "test_labels.csv")
    print(json.dumps(score(preds, labels, meta["naive_median_min"]), indent=2))


def step_score_file(files: list[str]) -> None:
    """Score any predictions file against a labels file, the way a judge would."""
    from delivery.dataset import load_config

    if len(files) != 2:
        raise SystemExit("usage: python -m delivery.cli score-file <predictions.csv> <labels.csv>")
    cfg = load_config()["predictions"]
    preds = pd.read_csv(files[0], dtype={cfg["id_column"]: str})
    labels = pd.read_csv(files[1], dtype={cfg["id_column"]: str})
    merged = labels.merge(preds, on=cfg["id_column"], how="left", suffixes=("_true", "_pred"))
    true, pred = merged[f"{cfg['value_column']}_true"], merged[f"{cfg['value_column']}_pred"]
    possible = true.between(5, 240)
    err = (pred - true).abs()[possible]
    print(json.dumps({
        "predictions_file": files[0],
        "rows": int(len(merged)), "missing_predictions": int(pred.isna().sum()),
        "scored_rows": int(possible.sum()), "skipped_impossible_labels": int((~possible).sum()),
        "mae": round(float(err.mean()), 3), "share_within_5_min": round(float((err <= 5).mean()), 4),
    }, indent=2))


def step_migrate(_: list[str]) -> None:
    from delivery import migrate

    migrate.main()


def step_explain(_: list[str]) -> None:
    from delivery import explain

    explain.main()


def step_ablation(_: list[str]) -> None:
    from delivery import ablation

    ablation.main()


def step_plans(_: list[str]) -> None:
    from delivery import query_plans

    query_plans.main()


def step_predict_file(files: list[str]) -> None:
    from delivery import predict_file

    predict_file.main(files)


def step_serve(_: list[str]) -> None:
    import uvicorn

    uvicorn.run("delivery.api:app", host="0.0.0.0", port=8000)


STEPS = {
    "data": step_data,
    "ingest": step_ingest,
    "check": step_check,
    "db": step_db,
    "train": step_train,
    "evaluate": step_evaluate,
    "score": step_score,
    "score-file": step_score_file,
    "migrate": step_migrate,
    "explain": step_explain,
    "ablation": step_ablation,
    "plans": step_plans,
    "predict-file": step_predict_file,
    "serve": step_serve,
}
ALL = ["data", "db", "train", "evaluate", "migrate", "explain", "ablation", "plans"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="delivery")
    parser.add_argument("step", choices=[*STEPS, "all"])
    parser.add_argument("files", nargs="*", help="input CSV files for ingest, check and predict-file")
    args = parser.parse_args(argv)
    try:
        for name in ALL if args.step == "all" else [args.step]:
            log.info("=== step: %s ===", name)
            STEPS[name](args.files)
    except FileNotFoundError as exc:
        log.error("missing input file: %s (run the earlier steps first)", exc.filename)
        return 1
    except ValueError as exc:
        log.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
