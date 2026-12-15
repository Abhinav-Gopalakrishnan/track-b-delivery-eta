"""One entry point for every pipeline step.

    python -m delivery.cli all        # data -> db -> train -> evaluate -> migrate -> explain -> plans
    python -m delivery.cli score      # score the committed predictions file (what judges run)
    python -m delivery.cli serve      # start the API on :8000
"""

from __future__ import annotations

import argparse
import json
import sys

import pandas as pd

from delivery.logs import get_logger

log = get_logger("delivery.cli")


def step_data() -> None:
    from delivery import clean, generate, split

    generate.main()
    clean.main()
    split.main()


def step_db() -> None:
    from delivery import load

    load.main()


def step_train() -> None:
    from delivery import train

    train.main()


def step_evaluate() -> None:
    from delivery import evaluate

    evaluate.main()


def step_score() -> None:
    from delivery.config import settings
    from delivery.evaluate import PRED_FILE, score

    meta = json.loads((settings.model_dir / "metadata.json").read_text())
    preds = pd.read_csv(settings.predictions_dir / PRED_FILE)
    labels = pd.read_csv(settings.data_dir / "sealed" / "test_labels.csv")
    print(json.dumps(score(preds, labels, meta["naive_median_min"]), indent=2))


def step_migrate() -> None:
    from delivery import migrate

    migrate.main()


def step_explain() -> None:
    from delivery import explain

    explain.main()


def step_plans() -> None:
    from delivery import query_plans

    query_plans.main()


def step_serve() -> None:
    import uvicorn

    uvicorn.run("delivery.api:app", host="0.0.0.0", port=8000)


STEPS = {
    "data": step_data,
    "db": step_db,
    "train": step_train,
    "evaluate": step_evaluate,
    "score": step_score,
    "migrate": step_migrate,
    "explain": step_explain,
    "plans": step_plans,
    "serve": step_serve,
}
ALL = ["data", "db", "train", "evaluate", "migrate", "explain", "plans"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="delivery")
    parser.add_argument("step", choices=[*STEPS, "all"])
    args = parser.parse_args(argv)
    try:
        for name in ALL if args.step == "all" else [args.step]:
            log.info("=== step: %s ===", name)
            STEPS[name]()
    except FileNotFoundError as exc:
        log.error("missing input file: %s (run the earlier steps first)", exc.filename)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
