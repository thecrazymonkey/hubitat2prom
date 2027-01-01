import json
import os
import requests
import time
import re

from flask import render_template, Flask, make_response, Response

app = Flask(__name__)

# Numeric values for text attributes. Dashboards and alerts depend on these, so
# add new states at the end rather than renumbering.
STATE_VALUES = {
    "thermostatOperatingState": {
        "idle": 0,
        "heating": 1,
        "cooling": 2,
        "fan only": 3,
        "pending heat": 4,
        "pending cool": 5,
        "vent economizer": 6,
    },
    "contact": {"closed": 0, "open": 1},
    "motion": {"inactive": 0, "active": 1},
    "acceleration": {"inactive": 0, "active": 1},
}

# Load the configuration values from environment variables - HE_URI and HE_TOKEN
# are mandatory, however a default collection of metrics is provided if the
# HE_METRICS env is missing.
try:
    base_uri = os.environ["HE_URI"]
    access_token = os.environ["HE_TOKEN"]
    collected_metrics = os.getenv("HE_METRICS", "battery,humidity,illuminance,level,switch,temperature,power,energy").split(",")
    request_timeout = float(os.getenv("HE_TIMEOUT", "10"))
except KeyError as e:
    print(f"Could not read the environment variable - {e}")

def get_devices():
    return requests.get(f"{base_uri}?access_token={access_token}", timeout=request_timeout)

def get_all_devices():
    return requests.get(f"{base_uri}/all?access_token={access_token}", timeout=request_timeout)

@app.route("/healthz")
def healthz():
    return app.response_class(
        response=json.dumps({"status": "ok"}),
        status=200,
        mimetype='application/json'
    )

@app.route("/info")
def info():
    try:
        result = get_devices()
        status_code = result.status_code
        http_status = 200
    except requests.RequestException as e:
        app.logger.warning("Hubitat /info request failed: %s", type(e).__name__)
        status_code = None
        http_status = 503
    res = {
        "status": {
            "CONNECTION": "ONLINE" if status_code == 200 else "OFFLINE",
            "CODE": status_code
        },
        "config": {
            "HE_URI": base_uri,
            "HE_TOKEN": "REDACTED",
            "HE_METRICS": collected_metrics
        }
    }
    response = app.response_class(
        response=json.dumps(res),
        status=http_status,
        mimetype='application/json'
    )
    return response

@app.route("/metrics")
def metrics():
    try:
        devices = get_all_devices()
    except requests.RequestException as e:
        app.logger.warning("Hubitat /metrics request failed: %s", type(e).__name__)
        return Response("Hubitat request failed\n", status=502, mimetype="text/plain")
    if devices.status_code == 200:
        device_attributes = []
        for device in devices.json():
            for attrib in device['attributes']:
                value = device['attributes'][attrib]
                # Is this a metric we should be collecting?
                if attrib in collected_metrics:
                    # Does it have a "proper" value?
                    if value is not None:
                        # If it's a switch, then change from text to binary values
                        if attrib == "switch":
                            if value  == "on":
                                value = 1
                            else:
                                value  = 0
                        if attrib == "power":
                            if value  == "on":
                                value  = 1
                            elif value == "off":
                                value = 0
                        if attrib in STATE_VALUES:
                            value = STATE_VALUES[attrib].get(value, value)
                        if attrib == "water":
                            if value == "dry":
                                value = 1
                            else:
                                value = 0
                        # A single non-numeric value makes Prometheus reject the whole scrape
                        try:
                            value = float(value)
                        except (TypeError, ValueError):
                            app.logger.warning("Skipping non-numeric value %r for %s on %s",
                                               value, attrib, device['label'])
                            continue
                        # Sanitize to allow Prometheus Ingestion
                        device_name = sanitize(device['name'])
                        device_label = sanitize(device['label'])
                        device_human_label = device['label']
                        device_type = sanitize(device['type'])
                        device_id = sanitize(device['id'])
                        metric_name = sanitize(attrib)
                        device_attributes.append({
                            "device_name": f"{device_name}",
                            "device_label": f"{device_label}",
                            "device_human_label": f"{device_human_label}",
                            "device_type": f"{device_type}",
                            "device_id": f"{device_id}",
                            "metric_name": f"{metric_name}",
                            "metric_value": f"{value}",
                            "metric_timestamp": time.time()})                            
        # Create the response
        response = make_response(render_template('base.txt',
                device_details=device_attributes
                ))
        # Make sure we return plain text otherwise Prometheus complains
        response.mimetype = "text/plain"
    else:
        response = devices
    return response


def sanitize(inputValue):
    return re.sub('[^a-z0-9]+', '_', inputValue.lower())

