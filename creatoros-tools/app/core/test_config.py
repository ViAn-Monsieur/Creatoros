
import unittest
from unittest.mock import patch

from app.core.config import Settings


class TestSettings(unittest.TestCase):

    def test_default_model(self):
        with patch.dict("os.environ", {}, clear=True):
            settings = Settings()

            self.assertEqual(
                settings.GEMINI_MODEL,
                "gemini-3.5-flash"
            )

    def test_validate_missing_api_key(self):
        settings = Settings()
        settings.GEMINI_API_KEY = None

        with self.assertRaises(ValueError):
            settings.validate()

    def test_validate_success(self):
        settings = Settings()
        settings.GEMINI_API_KEY = "test-api-key"

        settings.validate()

    def test_reject_invalid_temperature(self):
        settings = Settings()
        settings.GEMINI_API_KEY = "test-api-key"
        settings.GEMINI_TEMPERATURE = 3

        with self.assertRaises(ValueError):
            settings.validate()


if __name__ == "__main__":
    unittest.main()
