"""Feature engineering shared by training and live scoring.

Both paths call :func:`build_features`, which removes train/serve skew.
Missing values are forward-filled per machine, then filled with training
medians. Rolling means/trends make the model robust to constant sensor offsets
(calibration drift), because they describe change rather than absolute level.
"""
from __future__ import annotations

from typing import Dict

import pandas as pd

from .config import SENSORS

SHORT_WINDOW = 6     # 1 hour
LONG_WINDOW = 36     # 6 hours
SUFFIXES = ("last", "m6", "m36", "sd36", "trend")
FEATURE_COLUMNS = [f"{s}_{suffix}" for s in SENSORS for suffix in SUFFIXES]


def build_features(df: pd.DataFrame, medians: Dict[str, float]) -> pd.DataFrame:
    """Return one feature row per input row.

    ``df`` needs ``machine_id`` plus the sensor columns, ordered by time within
    each machine, with a unique index.
    """
    machine = df["machine_id"]
    values = df[list(SENSORS)].astype(float)
    values = values.groupby(machine).ffill()                 # carry last good value forward
    values = values.fillna(pd.Series(medians))               # nothing to carry -> training median
    out = {}
    for s in SENSORS:
        col = values[s]
        grouped = col.groupby(machine)
        short = grouped.rolling(SHORT_WINDOW, min_periods=1).mean().reset_index(level=0, drop=True)
        long_ = grouped.rolling(LONG_WINDOW, min_periods=1).mean().reset_index(level=0, drop=True)
        sd = grouped.rolling(LONG_WINDOW, min_periods=2).std().reset_index(level=0, drop=True)
        out[f"{s}_last"] = col
        out[f"{s}_m6"] = short
        out[f"{s}_m36"] = long_
        out[f"{s}_sd36"] = sd.fillna(0.0)
        out[f"{s}_trend"] = short - long_
    return pd.DataFrame(out, index=df.index)[FEATURE_COLUMNS]
