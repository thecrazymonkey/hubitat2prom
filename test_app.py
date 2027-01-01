import os
import unittest
from unittest import mock

import requests

os.environ["HE_URI"] = "http://hubitat.test/devices"
os.environ["HE_TOKEN"] = "test"
os.environ["HE_METRICS"] = "thermostatOperatingState,temperature,power,switch,contact,motion,acceleration"

import app


def scrape(**attributes):
    """Return {metric_name: value} as rendered by /metrics for one device."""
    device = {"name": "n", "label": "l", "type": "t", "id": "1", "attributes": attributes}
    hub = mock.Mock(status_code=200)
    hub.json.return_value = [device]
    with mock.patch.object(app, "get_all_devices", return_value=hub):
        body = app.app.test_client().get("/metrics").text
    lines = [line for line in body.splitlines() if line.strip()]
    # float() raises if any rendered value is not a number
    return {line.split("{")[0]: float(line.rsplit("} ", 1)[1]) for line in lines}


class MetricsTest(unittest.TestCase):
    def test_thermostat_operating_states(self):
        expected = {
            "idle": 0,
            "heating": 1,
            "cooling": 2,
            "fan only": 3,
            "pending heat": 4,
            "pending cool": 5,
            "vent economizer": 6,
        }
        for state, value in expected.items():
            with self.subTest(state=state):
                self.assertEqual(scrape(thermostatOperatingState=state),
                                 {"thermostatoperatingstate": value})

    def test_non_numeric_values_are_skipped_and_logged(self):
        with self.assertLogs(app.app.logger, "WARNING") as logs:
            result = scrape(thermostatOperatingState="something new", power="unknown", temperature="21.5")
        self.assertEqual(result, {"temperature": 21.5})
        self.assertEqual(len(logs.output), 2)

    def test_existing_conversions(self):
        self.assertEqual(scrape(switch="on", power="off", temperature=70),
                         {"switch": 1, "power": 0, "temperature": 70})

    def test_sensor_states(self):
        for attribute, off, on in (("contact", "closed", "open"),
                                   ("motion", "inactive", "active"),
                                   ("acceleration", "inactive", "active")):
            with self.subTest(attribute=attribute):
                self.assertEqual(scrape(**{attribute: off}), {attribute: 0})
                self.assertEqual(scrape(**{attribute: on}), {attribute: 1})
                self.assertEqual(scrape(**{attribute: "unknown"}), {})

    def test_info_does_not_expose_token(self):
        with mock.patch.object(app, "access_token", "secret-token"), \
                mock.patch.object(app, "get_devices", return_value=mock.Mock(status_code=200)):
            response = app.app.test_client().get("/info")
        self.assertNotIn("secret-token", response.text)
        self.assertEqual(response.json["status"], {"CONNECTION": "ONLINE", "CODE": 200})

    def test_healthz_returns_ok_without_calling_hubitat(self):
        with mock.patch.object(app, "get_devices") as mock_get_devices, \
                mock.patch.object(app, "get_all_devices") as mock_get_all_devices:
            response = app.app.test_client().get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {"status": "ok"})
        mock_get_devices.assert_not_called()
        mock_get_all_devices.assert_not_called()

    def test_requests_pass_timeout(self):
        with mock.patch.object(app.requests, "get") as mock_get:
            app.get_devices()
            app.get_all_devices()
        self.assertEqual(mock_get.call_count, 2)
        for call in mock_get.call_args_list:
            self.assertEqual(call.kwargs.get("timeout"), app.request_timeout)

    def test_info_handles_request_exception_without_leaking_token(self):
        err = requests.Timeout("https://hubitat.test?access_token=secret-token")
        with mock.patch.object(app, "access_token", "secret-token"), \
                mock.patch.object(app, "get_devices", side_effect=err), \
                self.assertLogs(app.app.logger, "WARNING") as logs:
            response = app.app.test_client().get("/info")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json["status"], {"CONNECTION": "OFFLINE", "CODE": None})
        self.assertNotIn("secret-token", response.text)
        self.assertFalse(any("secret-token" in msg for msg in logs.output))

    def test_metrics_handles_request_exception_without_leaking_token(self):
        err = requests.Timeout("https://hubitat.test?access_token=secret-token")
        with mock.patch.object(app, "access_token", "secret-token"), \
                mock.patch.object(app, "get_all_devices", side_effect=err), \
                self.assertLogs(app.app.logger, "WARNING") as logs:
            response = app.app.test_client().get("/metrics")
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("secret-token", response.text)
        self.assertFalse(any("secret-token" in msg for msg in logs.output))


if __name__ == "__main__":
    unittest.main()
