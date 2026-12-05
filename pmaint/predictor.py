"""Live scoring: keeps a short rolling buffer per machine and scores batches."""
from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Deque, Dict, List

import joblib
import pandas as pd

from .config import SENSORS
from .features import LONG_WINDOW, build_features


class Predictor:
    def __init__(self, model_path: Path) -> None:
        bundle = joblib.load(model_path)
        self.model = bundle["model"]
        self.features: List[str] = bundle["features"]
        self.medians: Dict[str, float] = bundle["medians"]
        self.baseline: Dict[str, Dict[str, float]] = bundle["baseline"]
        self.metrics: dict = bundle["metrics"]
        self._buffers: Dict[str, Deque[dict]] = {}

    def predict(self, readings: List[dict]) -> List[dict]:
        """Score one reading per machine with a single model call (batched)."""
        frames = []
        for r in readings:
            buf = self._buffers.setdefault(r["machine_id"], deque(maxlen=LONG_WINDOW))
            buf.append({s: r.get(s) for s in SENSORS})
            frame = pd.DataFrame(list(buf), columns=list(SENSORS), dtype=float)
            frame.insert(0, "machine_id", r["machine_id"])
            frames.append(frame)
        feats = build_features(pd.concat(frames, ignore_index=True), self.medians)
        # last row of each machine's block = current reading
        ends, pos = [], -1
        for f in frames:
            pos += len(f)
            ends.append(pos)
        X = feats.iloc[ends][self.features]
        proba = self.model.predict_proba(X)[:, 1]
        results = []
        for i, p in enumerate(proba):
            row = X.iloc[i]
            results.append({"probability": float(p), "drivers": self._drivers(row)})
        return results

    def _drivers(self, row: pd.Series, top: int = 2) -> List[dict]:
        """Sensors whose 1-hour mean deviates most from the healthy baseline."""
        scored = []
        for s in SENSORS:
            std = self.baseline["std"][s] or 1.0
            z = (row[f"{s}_m6"] - self.baseline["mean"][s]) / std
            scored.append({"sensor": s, "z": round(float(z), 2)})
        return sorted(scored, key=lambda d: -abs(d["z"]))[:top]
