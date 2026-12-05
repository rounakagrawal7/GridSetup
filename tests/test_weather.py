import unittest
from unittest.mock import patch

import grid_agent


class FakeResponse:
    def __init__(self, status_code, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        return self._payload


class WeatherTests(unittest.TestCase):
    def test_open_meteo_fallback_when_wttr_fails(self):
        responses = [
            FakeResponse(500, text=""),
            FakeResponse(
                200,
                {
                    "results": [
                        {
                            "name": "Kathmandu",
                            "latitude": 27.7,
                            "longitude": 85.3,
                        }
                    ]
                },
            ),
            FakeResponse(
                200,
                {
                    "current": {
                        "temperature_2m": 9.0,
                        "relative_humidity_2m": 85,
                        "precipitation": 0.0,
                        "weather_code": 0,
                        "wind_speed_10m": 4,
                    }
                },
            ),
        ]
        with patch.object(grid_agent._requests, "get", side_effect=responses) as get:
            result = grid_agent.Tools._weather("Kathmandu")
        self.assertIn("Weather for Kathmandu", result)
        self.assertIn("Clear sky", result)
        self.assertIn("9.0", result)
        self.assertIn("85%", result)
        self.assertEqual(get.call_count, 3)


if __name__ == "__main__":
    unittest.main()
