import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from main import app


class VersionEndpointTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_version_uses_configured_release(self):
        with patch.dict(os.environ, {"APP_VERSION": "a1b2c3d4"}):
            response = self.client.get("/version")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "application": "Terabits Deploy Platform",
                "version": "a1b2c3d4",
            },
        )

    def test_version_defaults_to_project_version(self):
        with patch.dict(os.environ):
            os.environ.pop("APP_VERSION", None)
            response = self.client.get("/version")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["version"], app.version)

    def test_home_endpoint(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "online")

    def test_health_endpoint(self):
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "healthy")
        self.assertEqual(response.json()["service"], "terabits-api")

    def test_application_info_endpoint(self):
        response = self.client.get("/api/v1/info")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "application": "Terabits Deploy Platform",
                "version": "0.1.0",
                "environment": "development",
            },
        )


if __name__ == "__main__":
    unittest.main()
