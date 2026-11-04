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

def test_llm_fallback_models_default():
    """Verify default fallback models list contains approved models in order."""
    settings = Settings(_env_file=None)
    assert settings.GROQ_LLM_MODEL == "openai/gpt-oss-120b"
    assert settings.llm_fallback_models == [
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
    ]

def test_llm_fallback_models_custom_env():
    """Verify fallback models list parses custom comma-separated env var."""
    os.environ["GROQ_LLM_MODELS_FALLBACK"] = "model-a, model-b , model-c"
    try:
        settings = Settings()
        assert settings.llm_fallback_models == ["model-a", "model-b", "model-c"]
    finally:
        os.environ.pop("GROQ_LLM_MODELS_FALLBACK", None)

def test_llm_fallback_models_empty_falls_back_to_primary():
    """Verify empty fallback setting safely defaults to [GROQ_LLM_MODEL]."""
    os.environ["GROQ_LLM_MODELS_FALLBACK"] = ""
    try:
        settings = Settings()
        assert settings.llm_fallback_models == [settings.GROQ_LLM_MODEL]
    finally:
        os.environ.pop("GROQ_LLM_MODELS_FALLBACK", None)


def test_ask_ai_model_and_limit_configuration():
    """Verify Ask AI model and student question limit default and env override."""
    settings = Settings(_env_file=None)
    assert settings.GROQ_ASK_AI_MODEL == "openai/gpt-oss-20b"
    assert settings.ASK_AI_DAILY_STUDENT_LIMIT == 15

    os.environ["GROQ_ASK_AI_MODEL"] = "custom-ask-model"
    os.environ["ASK_AI_DAILY_STUDENT_LIMIT"] = "25"
    try:
        custom_settings = Settings(_env_file=None)
        assert custom_settings.GROQ_ASK_AI_MODEL == "custom-ask-model"
        assert custom_settings.ASK_AI_DAILY_STUDENT_LIMIT == 25
    finally:
        os.environ.pop("GROQ_ASK_AI_MODEL", None)
        os.environ.pop("ASK_AI_DAILY_STUDENT_LIMIT", None)
