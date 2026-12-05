# Predictive Maintenance Dashboard with Real-Time Alerts

Simulated sensor stream -> Random Forest (24-hour failure prediction) -> live web dashboard -> webhook/email alerts. Python 3.9+; no database, no Kafka, no heavy installs.

## Architecture

```
Simulator (5 sensors x N machines, missing values, optional drift)
   -> Feature builder (ffill + median imputation, rolling mean/std/trend)
   -> RandomForest.predict_proba  (P[failure within 24 h])
   -> QualityMonitor (missing rate, shift vs healthy baseline)
   -> Alerter (threshold + consecutive readings + cooldown)
         -> logs/alerts.jsonl, webhook POST, SMTP email
   -> Flask API + dashboard (polls every second)
```

| File | Purpose |
|---|---|
| `pmaint/simulator.py` | Sensor generator and labelled history (temperature, vibration, pressure, rpm, current) |
| `pmaint/features.py` | Feature engineering shared by training and live scoring |
| `pmaint/train.py` | Trains and evaluates the classifier on held-out machines, saves `models/model.joblib` |
| `pmaint/predictor.py` | Batched live scoring + top driver sensors |
| `pmaint/monitor.py` | Missing-data and baseline-shift monitoring |
| `pmaint/alerts.py` | Alert rules and delivery |
| `pmaint/pipeline.py` | Stream loop and in-memory state |
| `pmaint/web.py`, `pmaint/templates/`, `pmaint/static/` | API and dashboard (Chart.js bundled, works offline) |
| `tests/` | pytest suite |

## Run in VS Code (Windows)

1. Unzip, then **File > Open Folder** and choose the `predictive_maintenance` folder (the one containing `run.py`).
2. Open a terminal: **Terminal > New Terminal**.
3. Create the environment:
   ```
   python -m venv .venv
   ```
4. Activate it:
   - PowerShell: `.venv\Scripts\Activate.ps1`
     If PowerShell blocks the script, run `Set-ExecutionPolicy -Scope Process Bypass` first and retry.
   - Command Prompt: `.venv\Scripts\activate.bat`
   - macOS/Linux: `source .venv/bin/activate`
5. Install dependencies: `pip install -r requirements.txt`
6. Select the interpreter: **Ctrl+Shift+P > Python: Select Interpreter > .venv**.
7. Start: `python run.py` (or press F5 and choose **Run dashboard**).
   The first start trains the model (about 30 seconds); later starts are instant.
8. Open **http://127.0.0.1:8000**.
9. Click **Inject fault** on a machine card. Within roughly a minute its probability climbs, crosses 70%, and an alert appears in the Alerts table and in `logs/alerts.jsonl`.

Stop with Ctrl+C. Run tests: `pip install -r requirements-dev.txt` then `pytest`.

### See webhook alerts arrive
1. Terminal 1: `python tools/webhook_sink.py`
2. Copy `.env.example` to `.env`, set `ALERT_WEBHOOK_URL=http://127.0.0.1:9000/alert`.
3. Terminal 2: `python run.py`, then click **Inject fault**. Terminal 1 prints the alert.

### Email alerts
Set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `ALERT_EMAIL_FROM`, `ALERT_EMAIL_TO` in `.env`. For Gmail use an app password with `smtp.gmail.com`, port 587. SMS: point `ALERT_WEBHOOK_URL` at a Twilio Function or similar.

## Docker runbook

```
docker compose up --build        # build, train model in the image, start app + webhook sink
```
- Dashboard: http://localhost:8000. Health check: `/health`.
- Alerts reach the `webhook-sink` container; read them with `docker compose logs -f webhook-sink`. Files are in `./logs`.
- Override settings in `.env` (see `.env.example`); to send alerts to a real endpoint set `ALERT_WEBHOOK_URL`.
- Stop: `docker compose down`. Retrain: `docker compose build --no-cache app`.

Troubleshooting: if the build fails with pip read-timeout or SSL errors, the network to pypi.org dropped; the Dockerfile already retries (10 retries, 100 s timeout), so run `docker compose up --build` again. Do not put `ALERT_WEBHOOK_URL=http://127.0.0.1:9000/alert` in `.env` when using Docker: inside a container 127.0.0.1 is the container itself, so leave it unset and the compose file points alerts at the `webhook-sink` container. Port 8000 busy -> change the left side of `ports` in `docker-compose.yml` (or `APP_PORT` locally). Container unhealthy -> `docker compose logs app`.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `ALERT_THRESHOLD` | 0.7 | Probability that triggers an alert |
| `ALERT_CONSECUTIVE` | 2 | Readings in a row above threshold before alerting |
| `ALERT_COOLDOWN_TICKS` | 120 | Minimum ticks between alerts per machine |
| `TICK_SECONDS` | 1.0 | Real seconds per sample (one sample = 10 simulated minutes). Use 0.2 for faster demos |
| `N_MACHINES` | 3 | Machines in the live stream |
| `MISSING_PROB` | 0.03 | Per-sensor chance of a missing value |
| `SIM_DRIFT` | 0 | 1 = slow calibration drift on the pressure sensor of the last machine |

## API

`GET /api/state` | `GET /api/history/<machine>?limit=120` | `GET /api/alerts` | `GET /api/model` | `POST /api/inject_fault/<machine>` | `GET /health`

## Design notes and limits

- **Data is synthetic.** The 24-hour label is derived from the simulator's failure schedule. Model metrics on held-out machines (`models/metrics.json`) are therefore high and will not match real equipment; with real data, replace `generate_history` with your historian export and keep the rest.
- **Streaming source:** the assignment allows a simulated generator, so Kafka is not used. The pipeline consumes `Simulator.step()`; swapping in a Kafka consumer that yields the same reading dicts needs no other change.
- **Missing data:** forward-fill per machine, then training medians; the dashboard shows each machine's missing rate.
- **Drift:** rolling-trend features are insensitive to constant sensor offsets. `QualityMonitor` flags sensors whose 24-hour mean moves more than 3 healthy standard deviations from baseline. It cannot tell calibration drift from genuine wear, and it does not correct the model; retrain with `python -m pmaint.train` on recent data when drift is confirmed.
- **Throughput:** each tick scores all machines in one batched model call. State lives in one process, so scale-out would need an external queue and store.
