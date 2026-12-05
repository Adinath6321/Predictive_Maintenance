"""Central configuration, read from environment variables (and an optional .env file)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# --- Domain constants shared by simulator, features and model -----------------
SENSORS = ("temperature", "vibration", "pressure", "rpm", "current")
UNITS = {
    "temperature": "degC",
    "vibration": "mm/s",
    "pressure": "kPa",
    "rpm": "rpm",
    "current": "A",
}
STEP_MINUTES = 10                                  # one sample = 10 simulated minutes
HORIZON_STEPS = 24 * 60 // STEP_MINUTES            # 144 samples = 24 hours


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (KEY=VALUE lines). Real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _get(name: str, default: str = "") -> str:
    value = os.environ.get(name, "")
    return value.strip() if value.strip() else default


def _flag(name: str, default: bool = False) -> bool:
    return _get(name, "1" if default else "0").lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    alert_threshold: float = 0.7
    warn_threshold: float = 0.4
    alert_consecutive: int = 2          # readings in a row above threshold before alerting
    alert_cooldown_ticks: int = 120     # minimum ticks between alerts for one machine
    tick_seconds: float = 1.0
    n_machines: int = 3
    missing_prob: float = 0.03
    sim_drift: bool = False
    live_seed: int = 2026
    webhook_url: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    email_from: str = ""
    email_to: str = ""
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    model_path: Path = ROOT / "models" / "model.joblib"
    log_dir: Path = ROOT / "logs"

    @classmethod
    def from_env(cls) -> "Settings":
        _load_dotenv(ROOT / ".env")
        return cls(
            alert_threshold=float(_get("ALERT_THRESHOLD", "0.7")),
            alert_consecutive=int(_get("ALERT_CONSECUTIVE", "2")),
            alert_cooldown_ticks=int(_get("ALERT_COOLDOWN_TICKS", "120")),
            tick_seconds=float(_get("TICK_SECONDS", "1.0")),
            n_machines=int(_get("N_MACHINES", "3")),
            missing_prob=float(_get("MISSING_PROB", "0.03")),
            sim_drift=_flag("SIM_DRIFT"),
            webhook_url=_get("ALERT_WEBHOOK_URL"),
            smtp_host=_get("SMTP_HOST"),
            smtp_port=int(_get("SMTP_PORT", "587")),
            smtp_user=_get("SMTP_USER"),
            smtp_password=_get("SMTP_PASSWORD"),
            email_from=_get("ALERT_EMAIL_FROM"),
            email_to=_get("ALERT_EMAIL_TO"),
            app_host=_get("APP_HOST", "127.0.0.1"),
            app_port=int(_get("APP_PORT", "8000")),
            model_path=Path(_get("MODEL_PATH", str(ROOT / "models" / "model.joblib"))),
            log_dir=Path(_get("LOG_DIR", str(ROOT / "logs"))),
        )
