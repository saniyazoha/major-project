import os
import pytest
from pydantic import ValidationError
from app.core.config import Settings


def test_database_url_configuration():
    """Verify Database configuration loads from DATABASE_URL."""
    custom_url = "postgresql+psycopg://user:pass@localhost:5432/testdb"
    os.environ["DATABASE_URL"] = custom_url
    try:
        settings = Settings()
        assert settings.DATABASE_URL == custom_url
    finally:
        os.environ.pop("DATABASE_URL", None)


def test_postgres_url_normalization():
    """Verify postgres:// is converted to postgresql+psycopg://."""
    legacy_url = "postgres://user:pass@dbhost:5432/dbname"
    os.environ["DATABASE_URL"] = legacy_url
    try:
        settings = Settings()
        assert settings.DATABASE_URL == "postgresql+psycopg://user:pass@dbhost:5432/dbname"
    finally:
        os.environ.pop("DATABASE_URL", None)


def test_secret_key_dev_allows_default():
    """Verify local development mode allows default development secret."""
    os.environ["ENVIRONMENT"] = "development"
    try:
        settings = Settings()
        assert settings.SECRET_KEY == "sabha-secret-key-phase1-backend-dev-mode-32bytes"
    finally:
        os.environ.pop("ENVIRONMENT", None)


def test_secret_key_production_rejects_default_fallback():
    """Verify production mode rejects the insecure development fallback."""
    os.environ["ENVIRONMENT"] = "production"
    try:
        with pytest.raises(ValidationError) as exc_info:
            Settings()
        assert "Insecure development fallback is prohibited" in str(exc_info.value)
    finally:
        os.environ.pop("ENVIRONMENT", None)


def test_secret_key_production_rejects_short_secret():
    """Verify production mode rejects secrets shorter than 32 characters."""
    os.environ["ENVIRONMENT"] = "production"
    os.environ["SECRET_KEY"] = "short-secret-key-12345"
    try:
        with pytest.raises(ValidationError) as exc_info:
            Settings()
        assert "at least 32 characters long" in str(exc_info.value)
    finally:
        os.environ.pop("ENVIRONMENT", None)
        os.environ.pop("SECRET_KEY", None)


def test_secret_key_production_accepts_strong_secret():
    """Verify production mode accepts an explicitly configured strong secret."""
    strong_secret = "c" * 40
    os.environ["ENVIRONMENT"] = "production"
    os.environ["SECRET_KEY"] = strong_secret
    try:
        settings = Settings()
        assert settings.SECRET_KEY == strong_secret
    finally:
        os.environ.pop("ENVIRONMENT", None)
        os.environ.pop("SECRET_KEY", None)
