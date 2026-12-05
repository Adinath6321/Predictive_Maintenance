"""Train the 24-hour failure classifier.  Run:  python -m pmaint.train"""
from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import joblib
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import average_precision_score, confusion_matrix, roc_auc_score

from .config import SENSORS, Settings
from .features import FEATURE_COLUMNS, build_features
from .simulator import generate_history

log = logging.getLogger(__name__)


def _make_model(n_estimators: int, seed: int) -> RandomForestClassifier:
    return RandomForestClassifier(
        n_estimators=n_estimators,
        min_samples_leaf=5,
        class_weight="balanced_subsample",   # failures are rare (~5% of rows)
        n_jobs=-1,
        random_state=seed,
    )


def _evaluate(model, X, y, thresholds) -> dict:
    proba = model.predict_proba(X)[:, 1]
    result = {"rows": int(len(y)), "positive_rate": round(float(y.mean()), 4)}
    if y.nunique() > 1:
        result["roc_auc"] = round(float(roc_auc_score(y, proba)), 4)
        result["pr_auc"] = round(float(average_precision_score(y, proba)), 4)
    for t in thresholds:
        pred = proba >= t
        tn, fp, fn, tp = confusion_matrix(y, pred, labels=[0, 1]).ravel()
        result[f"threshold_{t}"] = {
            "precision": round(float(tp / (tp + fp)), 4) if tp + fp else None,
            "recall": round(float(tp / (tp + fn)), 4) if tp + fn else None,
            "tp": int(tp), "fp": int(fp), "fn": int(fn), "tn": int(tn),
        }
    return result


def train(settings: Optional[Settings] = None, n_machines: int = 10, n_steps: int = 6000,
          n_estimators: int = 150, seed: int = 42, model_path: Optional[Path] = None) -> dict:
    settings = settings or Settings.from_env()
    path = Path(model_path or settings.model_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    log.info("Generating %d machines x %d steps of labelled history...", n_machines, n_steps)
    df = generate_history(n_machines, n_steps, seed, settings.missing_prob)
    medians = df[list(SENSORS)].median().to_dict()
    X = build_features(df, medians)
    y = df["label"]

    # Hold out whole machines (not random rows) so the test set is truly unseen.
    machine_ids = list(dict.fromkeys(df["machine_id"]))
    n_test = max(1, round(len(machine_ids) * 0.2))
    is_test = df["machine_id"].isin(machine_ids[-n_test:])

    log.info("Training RandomForest (%d trees) on %d rows...", n_estimators, int((~is_test).sum()))
    holdout_model = _make_model(n_estimators, seed).fit(X[~is_test], y[~is_test])
    thresholds = sorted({0.5, settings.alert_threshold})
    metrics = _evaluate(holdout_model, X[is_test], y[is_test], thresholds)
    metrics["holdout_machines"] = machine_ids[-n_test:]

    model = _make_model(n_estimators, seed).fit(X, y)       # final model uses all data
    importances = sorted(zip(FEATURE_COLUMNS, model.feature_importances_), key=lambda p: -p[1])
    metrics["top_features"] = [(n, round(float(v), 4)) for n, v in importances[:10]]
    metrics["trained_at"] = datetime.now(timezone.utc).isoformat()
    metrics["sklearn_version"] = sklearn.__version__

    healthy = df.loc[df["label"] == 0, list(SENSORS)]
    bundle = {
        "model": model,
        "features": FEATURE_COLUMNS,
        "medians": medians,
        "baseline": {"mean": healthy.mean().to_dict(), "std": healthy.std().to_dict()},
        "metrics": metrics,
    }
    joblib.dump(bundle, path, compress=3)
    path.with_name("metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    log.info("Saved model to %s", path)
    return metrics


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--machines", type=int, default=10)
    parser.add_argument("--steps", type=int, default=6000)
    parser.add_argument("--trees", type=int, default=150)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    metrics = train(n_machines=args.machines, n_steps=args.steps,
                    n_estimators=args.trees, seed=args.seed)
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
