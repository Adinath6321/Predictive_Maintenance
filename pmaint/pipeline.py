"""Streaming pipeline: simulator -> model -> quality monitor -> alerter -> in-memory state."""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Deque, Dict, List, Optional

from .alerts import Alerter
from .config import SENSORS, Settings
from .monitor import QualityMonitor
from .predictor import Predictor
from .simulator import Simulator

log = logging.getLogger(__name__)
HISTORY_POINTS = 300
FAILURE_BANNER_TICKS = 30


class Pipeline:
    def __init__(self, settings: Settings, simulator: Simulator, predictor: Predictor,
                 alerter: Alerter) -> None:
        self.s = settings
        self.sim = simulator
        self.predictor = predictor
        self.alerter = alerter
        self.monitor = QualityMonitor(predictor.baseline)
        self.tick = 0
        self._latest: Dict[str, dict] = {}
        self._history: Dict[str, Deque[dict]] = {
            mid: deque(maxlen=HISTORY_POINTS) for mid in simulator.machine_ids()}
        self._last_failure: Dict[str, int] = {}
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------- status logic
    def _status(self, probability: Optional[float]) -> str:
        if probability is None:
            return "NO DATA"
        if probability >= self.s.alert_threshold:
            return "ALERT"
        if probability >= self.s.warn_threshold:
            return "WARNING"
        return "OK"

    # --------------------------------------------------------------------- step
    def step(self) -> None:
        """Process one tick. Public so tests can drive the pipeline without a thread."""
        readings = self.sim.step(datetime.now(timezone.utc))
        predictions = self.predictor.predict(readings)
        for reading, pred in zip(readings, predictions):
            mid = reading["machine_id"]
            quality = self.monitor.update(reading)
            alert = self.alerter.evaluate(mid, pred["probability"], self.tick, pred["drivers"])
            if reading["event"] == "failure":
                self._last_failure[mid] = self.tick
            record = {
                "machine_id": mid,
                "ts": reading["ts"],
                "tick": self.tick,
                "sensors": {s: reading[s] for s in SENSORS},
                "probability": round(pred["probability"], 4),
                "status": self._status(pred["probability"]),
                "drivers": pred["drivers"],
                "quality": quality,
                "alert_fired": alert["id"] if alert else None,
                "recent_failure": self.tick - self._last_failure.get(mid, -10**9) < FAILURE_BANNER_TICKS,
            }
            with self._lock:
                self._latest[mid] = record
                self._history[mid].append(record)
        self.tick += 1

    def _run(self) -> None:
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                self.step()
            except Exception:                                # keep the stream alive
                log.exception("Pipeline step failed")
            self._stop.wait(max(0.0, self.s.tick_seconds - (time.monotonic() - started)))

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="pipeline", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        self.alerter.shutdown()

    # ------------------------------------------------------------------ queries
    def snapshot(self) -> dict:
        with self._lock:
            machines = [self._latest[m] for m in self.sim.machine_ids() if m in self._latest]
        return {
            "tick": self.tick,
            "threshold": self.s.alert_threshold,
            "warn_threshold": self.s.warn_threshold,
            "tick_seconds": self.s.tick_seconds,
            "machines": machines,
        }

    def history(self, machine_id: str, limit: int = 120) -> Optional[dict]:
        with self._lock:
            if machine_id not in self._history:
                return None
            rows: List[dict] = list(self._history[machine_id])[-limit:]
        return {
            "machine_id": machine_id,
            "threshold": self.s.alert_threshold,
            "ts": [r["ts"] for r in rows],
            "probability": [r["probability"] for r in rows],
            "sensors": {s: [r["sensors"][s] for r in rows] for s in SENSORS},
        }

    def inject_fault(self, machine_id: str) -> bool:
        return self.sim.force_fault(machine_id)
