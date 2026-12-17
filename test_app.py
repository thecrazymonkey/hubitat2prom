import os
import unittest
from unittest import mock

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


if __name__ == "__main__":
    unittest.main()
