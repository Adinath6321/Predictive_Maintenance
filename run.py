"""Entry point:  python run.py   ->  dashboard at http://127.0.0.1:8000"""
import logging

from waitress import serve

from pmaint.alerts import Alerter
from pmaint.config import Settings
from pmaint.pipeline import Pipeline
from pmaint.predictor import Predictor
from pmaint.simulator import Simulator
from pmaint.train import train
from pmaint.web import create_app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = Settings.from_env()
    if not settings.model_path.exists():
        logging.info("No trained model found - training one now (about 30 seconds)...")
        train(settings)

    predictor = Predictor(settings.model_path)
    simulator = Simulator(settings.n_machines, settings.live_seed, settings.missing_prob,
                          settings.sim_drift)
    pipeline = Pipeline(settings, simulator, predictor, Alerter(settings))
    pipeline.start()
    logging.info("Dashboard: http://%s:%d  (Ctrl+C to stop)", settings.app_host, settings.app_port)
    try:
        serve(create_app(pipeline), host=settings.app_host, port=settings.app_port, threads=4)
    finally:
        pipeline.stop()


if __name__ == "__main__":
    main()
