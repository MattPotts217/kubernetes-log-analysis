from flask import Flask, jsonify, request
import os, json, uuid
from datetime import datetime, timezone
import requests

app = Flask(__name__)

ANALYZER_URL = os.environ.get("ANALYZER_URL", "http://analyzer:8002")
AUDIT_LOG = os.environ.get("AUDIT_LOG", "/audit/audit.log")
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
    return jsonify(status="accepted", alerts=req.json().get("alerts", [])), 200

@app.after_request
def audit(response):
    if request.path == "/healthz":
        return response
    else:
        record = {
            "request_id": str(uuid.uuid4()),
            "method": request.method,
            "path": request.path,
            "source_ip": request.remote_addr,
            "status": response.status_code,
            "received_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        }
        try:
            with open(AUDIT_LOG, "a") as f:
                f.write(json.dumps(record) + "\n")
        except Exception as e:
            app.logger.error("audit write failed: %s", e)
    return response