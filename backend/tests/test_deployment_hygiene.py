import os
import sys
import importlib
import pytest
from pathlib import Path
from pydantic import ValidationError
from fastapi.testclient import TestClient

from app.core.config import Settings


def test_supabase_key_alias_maps_to_service_key():
    """Verify SUPABASE_KEY alias automatically populates SUPABASE_SERVICE_KEY if empty."""
    os.environ["SUPABASE_SERVICE_KEY"] = ""
    os.environ["SUPABASE_KEY"] = "test-service-key-alias-value"
    try:
        settings = Settings()
        assert settings.SUPABASE_SERVICE_KEY == "test-service-key-alias-value"
    finally:
        os.environ.pop("SUPABASE_SERVICE_KEY", None)
        os.environ.pop("SUPABASE_KEY", None)


def test_supabase_service_key_takes_precedence_over_alias():
    """Verify explicit SUPABASE_SERVICE_KEY takes precedence over SUPABASE_KEY alias."""
    os.environ["SUPABASE_SERVICE_KEY"] = "primary-service-key"
    os.environ["SUPABASE_KEY"] = "ignored-alias-key"
    try:
        settings = Settings()
        assert settings.SUPABASE_SERVICE_KEY == "primary-service-key"
    finally:
        os.environ.pop("SUPABASE_SERVICE_KEY", None)
        os.environ.pop("SUPABASE_KEY", None)


def test_production_environment_rejects_insecure_secret_keys():
    """Verify production strictly prohibits dev fallbacks and short keys."""
    for bad_key in [
        "sabha-secret-key-phase1-backend-dev-mode-32bytes",
        "your-secret-key-change-in-production-please",
        "secret",
        "changeme",
        "too-short-secret-key",
    ]:
        os.environ["ENVIRONMENT"] = "production"
        os.environ["SECRET_KEY"] = bad_key
        try:
            with pytest.raises(ValidationError):
                Settings()
        finally:
            os.environ.pop("ENVIRONMENT", None)
            os.environ.pop("SECRET_KEY", None)


def test_production_environment_accepts_secure_secret_key():
    """Verify production accepts valid 32+ character cryptographically random key."""
    os.environ["ENVIRONMENT"] = "production"
    os.environ["SECRET_KEY"] = "a" * 64
    try:
        settings = Settings()
        assert settings.SECRET_KEY == "a" * 64
    finally:
        os.environ.pop("ENVIRONMENT", None)
        os.environ.pop("SECRET_KEY", None)


def test_cors_origin_sanitization_and_wildcard_rejection():
    """Verify wildcard '*' is rejected and trailing slashes are removed."""
    os.environ["CORS_ORIGINS"] = "https://pilot.netlify.app/, *, http://localhost:5173"
    try:
        settings = Settings()
        origins = settings.cors_origins_list
        assert "https://pilot.netlify.app" in origins
        assert "https://pilot.netlify.app/" not in origins
        assert "*" not in origins
        assert "http://localhost:5173" in origins
    finally:
        os.environ.pop("CORS_ORIGINS", None)


def test_docs_disabled_in_production():
    """Verify FastAPI app completely disables /docs, /redoc, and /openapi.json when DOCS_ENABLED=False."""
    os.environ["DOCS_ENABLED"] = "false"
    try:
        import app.core.config
        importlib.reload(app.core.config)
        import app.main
        importlib.reload(app.main)

        client = TestClient(app.main.app)

        docs_resp = client.get("/docs")
        assert docs_resp.status_code == 404

        redoc_resp = client.get("/redoc")
        assert redoc_resp.status_code == 404

        openapi_resp = client.get("/openapi.json")
        assert openapi_resp.status_code == 404
    finally:
        os.environ.pop("DOCS_ENABLED", None)
        import app.core.config
        importlib.reload(app.core.config)
        import app.main
        importlib.reload(app.main)


def test_health_liveness_zero_io(client: TestClient):
    """Verify /health and /health/liveness return 200 without DB requirement."""
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}

    resp_alias = client.get("/health/liveness")
    assert resp_alias.status_code == 200
    assert resp_alias.json() == {"status": "ok"}


def test_readiness_probe_does_not_leak_database_credentials(client: TestClient, monkeypatch):
    """Verify failed readiness check returns 503 and sanitized message without credentials."""
    import app.api.routes.health as health_module

    def mock_ping_fail(db):
        raise RuntimeError("FATAL: connection to db.example.supabase.co failed with password=supersecretpass123")

    monkeypatch.setattr(health_module, "_ping_database", mock_ping_fail)

    response = client.get("/health/readiness")
    assert response.status_code == 503
    data = response.json()
    assert data["detail"] == "Database connection failed"
    assert "supersecretpass123" not in str(data)
    assert "password" not in str(data)


def test_gitignore_and_dockerignore_secret_exclusions():
    """Verify gitignore and dockerignore files exclude secret and certificate files."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    gitignore_path = repo_root / ".gitignore"
    dockerignore_root_path = repo_root / ".dockerignore"
    dockerignore_backend_path = repo_root / "backend" / ".dockerignore"

    assert gitignore_path.exists(), "Root .gitignore must exist"
    assert dockerignore_root_path.exists(), "Root .dockerignore must exist"
    assert dockerignore_backend_path.exists(), "Backend .dockerignore must exist"

    gitignore_content = gitignore_path.read_text(encoding="utf-8")
    dockerignore_root_content = dockerignore_root_path.read_text(encoding="utf-8")
    dockerignore_backend_content = dockerignore_backend_path.read_text(encoding="utf-8")

    required_patterns = [".env", ".env.*", "*.env", "*.pem", "*.key", "*.cert"]

    for pattern in required_patterns:
        assert pattern in gitignore_content, f"Root .gitignore missing {pattern}"
        assert pattern in dockerignore_root_content, f"Root .dockerignore missing {pattern}"
        assert pattern in dockerignore_backend_content, f"Backend .dockerignore missing {pattern}"


def test_alembic_head_revision_matches_expected():
    """Verify Alembic migration versions directory head is 012_add_concept_edges_table."""
    backend_dir = Path(__file__).resolve().parent.parent
    versions_dir = backend_dir / "alembic" / "versions"

    assert versions_dir.exists(), "alembic/versions directory must exist"

    version_files = [f.name for f in versions_dir.glob("*.py") if not f.name.startswith("__")]
    version_files.sort()

    assert len(version_files) == 12, f"Expected 12 migration files, found {len(version_files)}"
    assert version_files[-1].startswith("012_add_concept_edges_table"), (
        f"Latest migration must be 012_add_concept_edges_table, found {version_files[-1]}"
    )
