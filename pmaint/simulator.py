"""Sensor stream simulator.

Each machine runs healthy for a random lifetime, then wears out over the last
``DEGRADE_STEPS`` samples (temperature, vibration and current rise; pressure and
rpm fall; noise grows) until it fails and is replaced. The same generator
produces the labelled training history and the live stream, so the model sees
the same physics in both. Missing values (random and bursty) are injected on
purpose to exercise the pipeline's data-quality handling.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from .config import HORIZON_STEPS, SENSORS, STEP_MINUTES

DEGRADE_STEPS = 432            # wear ramps up over the last 72 h before failure
MIN_LIFE, MAX_LIFE = 1200, 3200
FAULT_REMAINING = 180          # "inject fault" jumps a machine to this many steps from failure

BASE = {"temperature": 70.0, "vibration": 2.0, "pressure": 100.0, "rpm": 1500.0, "current": 12.0}
NOISE = {"temperature": 1.2, "vibration": 0.12, "pressure": 1.5, "rpm": 12.0, "current": 0.35}
OFFSET_STD = {"temperature": 2.0, "vibration": 0.1, "pressure": 3.0, "rpm": 20.0, "current": 0.5}
WEAR_EFFECT = {"temperature": 25.0, "vibration": 3.5, "pressure": -18.0, "rpm": -150.0, "current": 4.0}
SIM_START = datetime(2026, 1, 1, tzinfo=timezone.utc)


@dataclass
class _Machine:
    machine_id: str
    offsets: Dict[str, float]
    remaining: int                      # steps until failure
    drift: float = 0.0                  # slow calibration drift (optional)
    dropout: Dict[str, int] = field(default_factory=dict)


class Simulator:
    def __init__(self, n_machines: int = 3, seed: int = 0, missing_prob: float = 0.03,
                 drift: bool = False) -> None:
        self.rng = np.random.default_rng(seed)
        self.missing_prob = missing_prob
        self.drift_enabled = drift
        self.tick = 0
        self.machines: List[_Machine] = [
            _Machine(
                machine_id=f"M{i + 1}",
                offsets={s: float(self.rng.normal(0, OFFSET_STD[s])) for s in SENSORS},
                remaining=self._new_life(),
            )
            for i in range(n_machines)
        ]

    # ------------------------------------------------------------------ helpers
    def _new_life(self) -> int:
        return int(self.rng.integers(MIN_LIFE, MAX_LIFE))

    @staticmethod
    def _wear(remaining: int) -> float:
        if remaining >= DEGRADE_STEPS:
            return 0.0
        return float(((DEGRADE_STEPS - remaining) / DEGRADE_STEPS) ** 2)

    def _dropped(self, machine: _Machine, sensor: str) -> bool:
        if self.missing_prob <= 0:
            return False
        if machine.dropout.get(sensor, 0) > 0:
            machine.dropout[sensor] -= 1
            return True
        if self.rng.random() < self.missing_prob:
            return True
        if self.rng.random() < 0.001:                      # occasional sensor outage burst
            machine.dropout[sensor] = int(self.rng.integers(3, 9))
            return True
        return False

    def machine_ids(self) -> List[str]:
        return [m.machine_id for m in self.machines]

    def force_fault(self, machine_id: str) -> bool:
        """Demo hook: push a machine into its wear-out phase right now."""
        for m in self.machines:
            if m.machine_id == machine_id:
                m.remaining = min(m.remaining, FAULT_REMAINING)
                return True
        return False

    # --------------------------------------------------------------------- step
    def step(self, ts: Optional[datetime] = None, with_labels: bool = False) -> List[dict]:
        """Advance one sample and return one reading per machine."""
        ts = ts or SIM_START + timedelta(minutes=STEP_MINUTES * self.tick)
        season = 3.0 * np.sin(2 * np.pi * (self.tick % HORIZON_STEPS) / HORIZON_STEPS)
        readings = []
        for i, m in enumerate(self.machines):
            wear = self._wear(m.remaining)
            reading: dict = {"machine_id": m.machine_id, "ts": ts.isoformat(), "tick": self.tick}
            for s in SENSORS:
                value = BASE[s] + m.offsets[s] + WEAR_EFFECT[s] * wear
                value += self.rng.normal(0, NOISE[s] * (1 + 1.5 * wear))
                if s == "temperature":
                    value += season
                if s == "pressure" and self.drift_enabled and i == len(self.machines) - 1:
                    value += m.drift
                if s == "vibration":
                    value = max(value, 0.0)
                reading[s] = None if self._dropped(m, s) else round(float(value), 3)
            reading["event"] = None
            if with_labels:
                reading["label"] = int(m.remaining <= HORIZON_STEPS)
            if self.drift_enabled and i == len(self.machines) - 1:
                m.drift = min(m.drift + 0.02, 12.0)
            if m.remaining <= 0:                           # breakdown, then replacement
                reading["event"] = "failure"
                m.remaining = self._new_life()
                m.drift = 0.0
            else:
                m.remaining -= 1
            readings.append(reading)
        self.tick += 1
        return readings


def generate_history(n_machines: int = 10, n_steps: int = 6000, seed: int = 42,
                     missing_prob: float = 0.03) -> pd.DataFrame:
    """Labelled history: label = 1 when the machine fails within the next 24 h."""
    sim = Simulator(n_machines=n_machines, seed=seed, missing_prob=missing_prob)
    rows: List[dict] = []
    for _ in range(n_steps):
        rows.extend(sim.step(with_labels=True))
    return pd.DataFrame(rows)
