# Submission Report

## Objective and architecture

This project demonstrates predictive maintenance using a synthetic five-sensor stream for multiple machines. The simulator feeds engineered sensor features to a Random Forest that estimates failure risk within 24 hours; a live pipeline also monitors data quality and sensor shifts, serves a dashboard and JSON API, and delivers threshold alerts to a JSONL log and optional webhook.

## Requirement checklist

The five checklist items below map the implemented system components to evidence captured during this run.

| Requirement | Implementing files | Evidence |
|---|---|---|
| Generate machine sensor readings and support fault injection | `pmaint/simulator.py`, `pmaint/web.py` | `POST /api/inject_fault/M1` returned `{"machine_id":"M1","status":"fault injected"}`. |
| Train and evaluate a 24-hour failure predictor | `pmaint/train.py`, `pmaint/features.py`, `pmaint/predictor.py`, `models/metrics.json` | Metrics report ROC AUC `1.0`, PR AUC `0.9992`, and results at thresholds `0.5` and `0.7` in the table below. |
| Process live readings and monitor data quality and sensor shifts | `pmaint/pipeline.py`, `pmaint/monitor.py` | `GET /api/state` showed M1 with `shift_flag: true` and shifted sensors (`temperature`, `vibration`, `pressure`, `current`). |
| Provide a dashboard and health/model/state/alert API | `pmaint/web.py`, `pmaint/templates/index.html`, `pmaint/static/app.js`, `pmaint/static/style.css` | `GET /health` returned `{"status":"ok","tick":202}`; `GET /api/model` returned the metrics recorded in `models/metrics.json`. |
| Send threshold alerts to a log and webhook | `pmaint/alerts.py`, `tools/webhook_sink.py` | The sink printed an M1 alert; `logs/alerts.jsonl` contains the alert; `GET /api/alerts` reported webhook delivery `ok`. |

## Assignment requirement status

| Assignment requirement | Status | Where and evidence |
|---|---|---|
| Streaming sensor data, at least 5 metrics | Met (simulated generator) | `pmaint/simulator.py` streams temperature, vibration, pressure, rpm and current for 3 machines. Kafka is not used because the assignment allows a simulated generator. |
| Binary classifier for failure within 24 hours | Met | Random Forest in `pmaint/train.py`, evaluated on held-out machines (see Model results). |
| Real-time dashboard with live values, failure probability and alert triggers | Met | `pmaint/templates/index.html`, `pmaint/static/app.js`; run locally at `http://127.0.0.1:8000`. |
| Alert when probability exceeds the threshold | Met for log and webhook | Threshold 0.7. Log and webhook delivery verified (`webhook: ok`). Email is implemented through SMTP but was not exercised because no SMTP server was configured (`email: disabled`). |
| Docker containerization and runbook | Partly met | `Dockerfile`, `docker-compose.yml` and the README runbook are provided. The image build was attempted in GitHub Codespaces and failed at the dependency-install step because downloads from pypi.org timed out; the containers were therefore not verified to run. The same commands (install, model training, server start, health check, alert delivery) were run outside Docker and worked. |
| Handles missing data | Met | About 3% random plus burst missing values are injected; forward-fill then median imputation; missing rate is shown on the dashboard. |
| Handles sensor drift | Met for detection | Drift test in "Additional tests". Drift is flagged, not corrected automatically. |
| Handles high-velocity streams | Measured, with limits | See Throughput: below the 0.1 s tick target at 50 and 200 machines on the development laptop. |
| Automated tests | Met | `pytest`: 6 passed (8.06 s on the development machine). |

## Model results

Values below are copied from `models/metrics.json` (12,000 holdout rows; holdout machines M9 and M10).

| Measure | Result |
|---|---:|
| ROC AUC | 1.0 |
| PR AUC | 0.9992 |
| Precision at threshold 0.5 | 0.9571 |
| Recall at threshold 0.5 | 1.0 |
| Precision at threshold 0.7 | 0.9744 |
| Recall at threshold 0.7 | 0.9828 |

## Alert evidence

Fault injection returned:

```json
{
  "machine_id": "M1",
  "status": "fault injected"
}
```

Webhook sink terminal output:

```text
Webhook sink listening on http://0.0.0.0:9000/alert
[21:51:45] WEBHOOK RECEIVED: Machine M1: failure probability 75% (threshold 70%) within 24 h.
```

The last line read from `logs/alerts.jsonl` was:

```json
{"id": 1, "ts": "2026-12-01T16:21:45.654680+00:00", "machine_id": "M1", "probability": 0.7477, "threshold": 0.7, "drivers": [{"sensor": "vibration", "z": 5.52}, {"sensor": "pressure", "z": -4.71}], "message": "Machine M1: failure probability 75% (threshold 70%) within 24 h.", "delivery": {"log": "pending", "webhook": "pending", "email": "pending"}}
```

The live API response from `GET /api/alerts` contained alert id `1` for M1, probability `0.7477`, and delivery statuses `log: ok`, `webhook: ok`, `email: disabled`. The JSONL entry records delivery as pending because it is written before webhook delivery finishes; the in-memory API record subsequently shows the completed delivery result.

Health check output:

```json
{"status":"ok","tick":202}
```

## Additional tests

### Drift detection

With `SIM_DRIFT=1` and `TICK_SECONDS=0.1`, M3 first reported `pressure` in `quality.shifted_sensors` at tick `691`, about `70.3` seconds into polling; `quality.shift_z.pressure` was `3.03`. At that sample, M1 and M2 had no shifted sensors. The drift monitor flags a shift from the healthy baseline and cannot tell drift from genuine wear.

### Alert latency

With `TICK_SECONDS=0.1`, fault injection for M1 began at `2026-12-03T02:13:53.0493657+05:30`. The state immediately before the POST was tick `409`; immediately after it, tick `410`. The first M1 alert had server timestamp `2026-12-02T20:43:58.084939+00:00`, giving `5.036` seconds from the injection request start. Its probability was `0.7495`. The state tick when the alert was first observed was `466`; delivery at retrieval was `log: ok`, `webhook: pending`, `email: pending`. The alert response did not include its creation tick.

### Throughput

Both measurements used `TICK_SECONDS=0.1`; tick rate is the tick difference divided by the measured interval, and readings per second is tick rate multiplied by the returned machine count.

| Machines | Ticks (start → end) | Elapsed | Ticks/sec | Readings/sec |
|---:|---:|---:|---:|---:|
| 50 | 149 → 418 (Δ269) | 30.041 s | 8.954 | 447.717 |
| 200 | 63 → 211 (Δ148) | 30.048 s | 4.925 | 985.089 |

## How to run

In PowerShell from the project root:

1. Create and activate a virtual environment:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

   If PowerShell blocks activation, allow scripts for this terminal only and activate again:

   ```powershell
   Set-ExecutionPolicy -Scope Process Bypass
   .\.venv\Scripts\Activate.ps1
   ```

2. Install runtime dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   ```

3. For webhook demonstration, copy `.env.example` to `.env` and set:

   ```text
   ALERT_WEBHOOK_URL=http://127.0.0.1:9000/alert
   ```

4. In one terminal, start the sink:

   ```powershell
   python tools\webhook_sink.py
   ```

5. In another terminal, start the dashboard:

   ```powershell
   python run.py
   ```

   Open `http://127.0.0.1:8000`.

6. In a third terminal, trigger a demo fault:

   ```powershell
   Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/inject_fault/M1
   ```

7. To run the tests, install development dependencies and invoke pytest:

   ```powershell
   python -m pip install -r requirements-dev.txt
   pytest
   ```

## Limitations

- The sensor and failure data are synthetic; the reported model metrics do not establish performance on real equipment.
- Kafka is not used because the assignment allows a simulated generator.
- Drift is detected and flagged for review, but it is not automatically corrected.
- Docker was not verified: the containers were not built or run successfully (see the status table). Run `docker compose up --build` to verify on a machine with reliable access to pypi.org.
- Email delivery was not exercised. The pipeline runs in a single process; scaling beyond that would need an external queue and store.
- Throughput was measured on one development laptop while other programs were running, so the figures are a conservative floor.
