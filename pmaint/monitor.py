"""Data-quality and baseline-shift monitoring per machine."""
from __future__ import annotations

from collections import deque
from typing import Deque, Dict

import numpy as np

from .config import SENSORS

WINDOW = 144          # 24 h of samples
MIN_SAMPLES = 36
SHIFT_Z_LIMIT = 3.0   # |window mean - healthy mean| in healthy standard deviations


class QualityMonitor:
    """Tracks missing-data rate and how far each sensor has moved from the healthy baseline.

    A large shift means "this machine no longer looks like training-time healthy data": either
    genuine wear or sensor calibration drift. It is flagged for review, not auto-corrected.
    """

    def __init__(self, baseline: Dict[str, Dict[str, float]]) -> None:
        self.baseline = baseline
        self._missing: Dict[str, Deque[int]] = {}
        self._values: Dict[str, Dict[str, Deque[float]]] = {}

    def update(self, reading: dict) -> dict:
        mid = reading["machine_id"]
        missing = self._missing.setdefault(mid, deque(maxlen=WINDOW))
        values = self._values.setdefault(mid, {s: deque(maxlen=WINDOW) for s in SENSORS})
        n_missing = 0
        for s in SENSORS:
            v = reading.get(s)
            if v is None:
                n_missing += 1
            else:
                values[s].append(v)
        missing.append(n_missing)

        shifts: Dict[str, float] = {}
        for s in SENSORS:
            if len(values[s]) >= MIN_SAMPLES:
                std = self.baseline["std"][s] or 1.0
                shifts[s] = round(float((np.mean(values[s]) - self.baseline["mean"][s]) / std), 2)
        flagged = [s for s, z in shifts.items() if abs(z) > SHIFT_Z_LIMIT]
        return {
            "missing_rate": round(sum(missing) / (len(missing) * len(SENSORS)), 4),
            "shift_z": shifts,
            "shift_flag": bool(flagged),
            "shifted_sensors": flagged,
        }
