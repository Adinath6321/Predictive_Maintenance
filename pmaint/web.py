"""Flask app: JSON API + dashboard page."""
from __future__ import annotations

from flask import Flask, jsonify, render_template, request

from .config import SENSORS, UNITS
from .pipeline import Pipeline


def create_app(pipeline: Pipeline) -> Flask:
    app = Flask(__name__)

    @app.get("/")
    def index():
        return render_template("index.html", sensors=SENSORS, units=UNITS)

    @app.get("/health")
    def health():
        return jsonify(status="ok", tick=pipeline.tick)

    @app.get("/api/state")
    def state():
        return jsonify(pipeline.snapshot())

    @app.get("/api/history/<machine_id>")
    def history(machine_id: str):
        limit = min(max(request.args.get("limit", 120, type=int), 1), 300)
        data = pipeline.history(machine_id, limit)
        if data is None:
            return jsonify(error=f"unknown machine '{machine_id}'"), 404
        return jsonify(data)

    @app.get("/api/alerts")
    def alerts():
        return jsonify(list(pipeline.alerter.history)[:50])

    @app.get("/api/model")
    def model_info():
        return jsonify(pipeline.predictor.metrics)

    @app.post("/api/inject_fault/<machine_id>")
    def inject_fault(machine_id: str):
        if not pipeline.inject_fault(machine_id):
            return jsonify(error=f"unknown machine '{machine_id}'"), 404
        return jsonify(status="fault injected", machine_id=machine_id)

    return app
