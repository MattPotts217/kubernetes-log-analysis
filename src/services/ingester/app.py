from flask import Flask, jsonify, request
import os
import requests

app = Flask(__name__)

ANALYZER_URL = os.environ.get("ANALYZER_URL", "http://analyzer:8002")

@app.get("/healthz")
def healthz():
    return jsonify(ok=True)

REQUIRED = ["timestamp", "source_ip", "event_type", "service"]

def forward(log):
    try:
        return requests.post(
                f"{ANALYZER_URL}/analyze",
                json=log,
                timeout=2
            )
    except requests.ConnectionError:
        return requests.post(
                f"{ANALYZER_URL}/analyze",
                json=log,
                timeout=2
            )

@app.post("/ingest")
def ingest():
    log = request.get_json(silent=True)
    if not isinstance(log, dict):
        return jsonify(error="Body is not JSON"), 400
    missing = [f for f in REQUIRED if log.get(f) == None or log.get(f) == ""]
    if missing:
        return jsonify(error=f"missing fields: {missing}"), 400
    try:
        req = forward(log)
        req.raise_for_status()
    except requests.RequestException as e:
        return jsonify(error="analyzer unavailable"), 503
    return jsonify(status="accepted", alerts=req.json()), 200