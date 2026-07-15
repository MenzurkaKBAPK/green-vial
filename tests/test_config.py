"""Unit tests for environment parsing and PostgreSQL URL construction."""

import importlib.util
import os
import unittest
from pathlib import Path
from unittest.mock import patch

CONFIG_PATH = Path(__file__).resolve().parents[1] / "discord" / "config.py"


def _load_config():
    """Load Discord configuration under an isolated module name.

    Returns:
        Imported configuration module.
    """
    specification = importlib.util.spec_from_file_location("tested_config", CONFIG_PATH)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


class ConfigTests(unittest.TestCase):
    """Verify safe boolean parsing and remote database configuration."""

    @classmethod
    def setUpClass(cls) -> None:
        """Import the configuration module once for all tests."""
        cls.config = _load_config()

    def test_parse_bool_accepts_conventional_values(self) -> None:
        """Accept common true and false spellings without using eval."""
        for value in ("true", "TRUE", "1", "yes", "on"):
            self.assertTrue(self.config.parse_bool(value))
        for value in ("false", "FALSE", "0", "no", "off"):
            self.assertFalse(self.config.parse_bool(value))

    def test_parse_bool_rejects_unknown_values(self) -> None:
        """Reject arbitrary text instead of executing it."""
        with self.assertRaises(ValueError):
            self.config.parse_bool("__import__('os')")

    def test_database_url_uses_db_variables_and_escapes_credentials(self) -> None:
        """Build a psycopg URL with escaped user, password, and database names."""
        environment = {
            "DB_NAME": "green vial",
            "DB_HOST": "pg.example.test",
            "DB_PORT": "5433",
            "DB_USER": "user@example.test",
            "DB_PASSWORD": "p@ss/word",
            "DB_SSLMODE": "require",
        }
        with patch.dict(os.environ, environment, clear=True):
            url = self.config.get_database_url()
        self.assertEqual(
            "postgresql+psycopg://user%40example.test:p%40ss%2Fword"
            "@pg.example.test:5433/green+vial?sslmode=require",
            url,
        )

    def test_database_url_reports_missing_variables(self) -> None:
        """List required variables when no database configuration is present."""
        with (
            patch.dict(os.environ, {}, clear=True),
            self.assertRaisesRegex(RuntimeError, "DB_NAME"),
        ):
            self.config.get_database_url()


if __name__ == "__main__":
    unittest.main()
