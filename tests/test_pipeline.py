import json

import numpy as np
import pytest

from pmaint.alerts import Alerter
from pmaint.config import HORIZON_STEPS, SENSORS, Settings
from pmaint.features import FEATURE_COLUMNS, build_features
from pmaint.pipeline import Pipeline
from pmaint.predictor import Predictor
from pmaint.simulator import Simulator, generate_history
from pmaint.train import train
from pmaint.web import create_app


@pytest.fixture(scope="module")
def settings(tmp_path_factory):
    root = tmp_path_factory.mktemp("pm")
    return Settings(model_path=root / "model.joblib", log_dir=root / "logs",
                    alert_consecutive=2, alert_cooldown_ticks=50)


@pytest.fixture(scope="module")
def trained(settings):
    return train(settings, n_machines=5, n_steps=4000, n_estimators=40)


def test_history_has_labels_and_missing_values():
    df = generate_history(n_machines=3, n_steps=3000, seed=1)
    assert 0.01 < df["label"].mean() < 0.2
    assert (df["event"] == "failure").any()
    assert df[list(SENSORS)].isna().mean().max() > 0       # missing data is injected
    assert len(SENSORS) >= 5


def test_label_matches_failure_horizon():
    df = generate_history(n_machines=1, n_steps=3500, seed=3, missing_prob=0)
    fail_rows = df.index[df["event"] == "failure"]
    assert len(fail_rows) >= 1
    f = fail_rows[0]
    assert df.loc[f - HORIZON_STEPS, "label"] == 1
    assert df.loc[f - HORIZON_STEPS - 1, "label"] == 0


def test_features_have_no_nans_even_with_missing_input():
    df = generate_history(n_machines=2, n_steps=500, seed=2, missing_prob=0.3)
    medians = df[list(SENSORS)].median().to_dict()
    feats = build_features(df, medians)
    assert list(feats.columns) == FEATURE_COLUMNS
    assert not feats.isna().any().any()


def test_model_quality(trained):
    assert trained["roc_auc"] > 0.95


def test_alert_debounce_and_cooldown(settings):
    alerter = Alerter(settings)
    assert alerter.evaluate("M1", 0.9, 0, []) is None            # first high reading: wait
    assert alerter.evaluate("M1", 0.9, 1, []) is not None        # second in a row: fire
    assert alerter.evaluate("M1", 0.95, 2, []) is None           # cooldown
    assert alerter.evaluate("M1", 0.2, 3, []) is None            # recovers
    assert alerter.evaluate("M2", None, 3, []) is None           # missing prediction never alerts
    alerter.shutdown()
    assert (settings.log_dir / "alerts.jsonl").exists()


def test_end_to_end_api_and_fault_alert(settings, trained):
    sim = Simulator(3, seed=7, missing_prob=0.03)
    pipe = Pipeline(settings, sim, Predictor(settings.model_path), Alerter(settings))
    client = create_app(pipe).test_client()

    for _ in range(40):
        pipe.step()
    state = client.get("/api/state").get_json()
    assert len(state["machines"]) == 3
    assert all(0 <= m["probability"] <= 1 for m in state["machines"])
    assert client.get("/health").get_json()["status"] == "ok"
    assert client.get("/api/history/M1?limit=10").get_json()["probability"]
    assert client.get("/api/history/nope").status_code == 404
    assert client.post("/api/inject_fault/nope").status_code == 404

    assert client.post("/api/inject_fault/M2").status_code == 200
    for _ in range(150):
        pipe.step()
    pipe.alerter.shutdown()
    alerts = client.get("/api/alerts").get_json()
    assert any(a["machine_id"] == "M2" for a in alerts)
    log_lines = (settings.log_dir / "alerts.jsonl").read_text().splitlines()
    assert json.loads(log_lines[-1])["probability"] >= settings.alert_threshold
