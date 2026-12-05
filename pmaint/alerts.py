"""Alert evaluation and delivery (log file + webhook + email)."""
from __future__ import annotations

import json
import logging
import smtplib
import threading
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Deque, Dict, List, Optional

from .config import Settings

log = logging.getLogger(__name__)


class Alerter:
    """Fires when probability stays at/above the threshold for N consecutive readings.

    The streak requirement suppresses one-sample spikes; the cooldown stops repeat alerts
    for the same machine. Delivery runs on worker threads so slow endpoints never stall
    the stream.
    """

    def __init__(self, settings: Settings) -> None:
        self.s = settings
        self.history: Deque[dict] = deque(maxlen=200)
        self._streak: Dict[str, int] = {}
        self._next_allowed: Dict[str, int] = {}
        self._counter = 0
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="alert")
        settings.log_dir.mkdir(parents=True, exist_ok=True)
        self._log_file = settings.log_dir / "alerts.jsonl"

    # ---------------------------------------------------------------- decision
    def evaluate(self, machine_id: str, probability: Optional[float], tick: int,
                 drivers: List[dict]) -> Optional[dict]:
        if probability is None or probability < self.s.alert_threshold:
            self._streak[machine_id] = 0
            return None
        self._streak[machine_id] = self._streak.get(machine_id, 0) + 1
        if self._streak[machine_id] < self.s.alert_consecutive:
            return None
        if tick < self._next_allowed.get(machine_id, -1):
            return None
        self._next_allowed[machine_id] = tick + self.s.alert_cooldown_ticks

        with self._lock:
            self._counter += 1
            alert_id = self._counter
        alert = {
            "id": alert_id,
            "ts": datetime.now(timezone.utc).isoformat(),
            "machine_id": machine_id,
            "probability": round(probability, 4),
            "threshold": self.s.alert_threshold,
            "drivers": drivers,
            "message": (f"Machine {machine_id}: failure probability {probability:.0%} "
                        f"(threshold {self.s.alert_threshold:.0%}) within 24 h."),
            "delivery": {"log": "pending", "webhook": "pending", "email": "pending"},
        }
        self.history.appendleft(alert)
        self._pool.submit(self._deliver, alert)
        return alert

    # ---------------------------------------------------------------- delivery
    def _deliver(self, alert: dict) -> None:
        log.warning("ALERT %s", alert["message"])
        d = alert["delivery"]
        d["log"] = self._write_log(alert)
        d["webhook"] = self._send_webhook(alert)
        d["email"] = self._send_email(alert)

    def _write_log(self, alert: dict) -> str:
        try:
            with open(self._log_file, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(alert) + "\n")
            return "ok"
        except OSError as exc:
            return f"failed: {exc}"

    def _send_webhook(self, alert: dict) -> str:
        if not self.s.webhook_url:
            return "disabled"
        body = json.dumps({**alert, "text": alert["message"]}).encode("utf-8")
        request = urllib.request.Request(
            self.s.webhook_url, data=body, headers={"Content-Type": "application/json"})
        last_error = ""
        for _ in range(3):                                   # simple retry
            try:
                with urllib.request.urlopen(request, timeout=5) as resp:
                    if 200 <= resp.status < 300:
                        return "ok"
                    last_error = f"HTTP {resp.status}"
            except Exception as exc:                         # network errors are expected here
                last_error = str(exc)
        return f"failed: {last_error}"

    def _send_email(self, alert: dict) -> str:
        if not (self.s.smtp_host and self.s.email_to):
            return "disabled"
        msg = EmailMessage()
        msg["Subject"] = f"[Predictive Maintenance] {alert['machine_id']} failure risk {alert['probability']:.0%}"
        msg["From"] = self.s.email_from or self.s.smtp_user or "alerts@localhost"
        msg["To"] = self.s.email_to
        drivers = ", ".join(f"{d['sensor']} (z={d['z']})" for d in alert["drivers"])
        msg.set_content(f"{alert['message']}\nTime: {alert['ts']}\nMain drivers: {drivers}\n")
        try:
            with smtplib.SMTP(self.s.smtp_host, self.s.smtp_port, timeout=10) as smtp:
                smtp.starttls()
                if self.s.smtp_user:
                    smtp.login(self.s.smtp_user, self.s.smtp_password)
                smtp.send_message(msg)
            return "ok"
        except Exception as exc:
            return f"failed: {exc}"

    def shutdown(self) -> None:
        self._pool.shutdown(wait=True)
