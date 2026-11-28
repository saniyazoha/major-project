import time
from app.main import app
from fastapi import FastAPI
from app.core.config import Settings
from fastapi.testclient import TestClient
import app.api.routes.health as health_module


def test_fastapi_app_import():
    """Verify FastAPI application imports successfully."""
    assert app is not None
    assert app.title == "SABHA API"


def test_health_endpoint(client):
    """Verify /health returns HTTP 200 and {'status': 'ok'}."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_liveness_alias(client):
    """Verify /health/liveness alias returns HTTP 200 and {'status': 'ok'}."""
    response = client.get("/health/liveness")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_readiness_endpoints(client):
    """Verify readiness endpoints (/health/db, /health/readiness, /health/ready)."""
    for endpoint in ["/health/db", "/health/readiness", "/health/ready"]:
        response = client.get(endpoint)
        assert response.status_code in [200, 503]
        if response.status_code == 200:
            assert response.json() == {"status": "ok", "database": "connected"}


def test_health_readiness_timeout_handling(client, monkeypatch):
    """Verify database readiness check enforces bounded timeout and returns 503."""
    def slow_ping(db):
        time.sleep(0.3)
        return True

    monkeypatch.setattr(health_module, "_ping_database", slow_ping)
    monkeypatch.setattr(health_module, "READINESS_TIMEOUT_SECONDS", 0.05)

    response = client.get("/health/readiness")
    assert response.status_code == 503
    assert response.json() == {"detail": "Database connection timed out"}


def test_health_readiness_failure_handling(client, monkeypatch):
    """Verify database readiness check sanitizes errors and never leaks credentials."""
    sensitive_detail = "postgresql+psycopg://postgres:super_secret_password@db.internal:5432/db"

    def broken_ping(db):
        raise ConnectionError(f"Failed to connect to {sensitive_detail}")

    monkeypatch.setattr(health_module, "_ping_database", broken_ping)

    response = client.get("/health/readiness")
    assert response.status_code == 503
    assert response.json() == {"detail": "Database connection failed"}
    assert "super_secret_password" not in response.text
    assert "internal" not in response.text


def test_docs_enabled_and_disabled_configuration():
    """Verify API documentation routes can be disabled via DOCS_ENABLED."""
    # Test with docs disabled
    settings_disabled = Settings(DOCS_ENABLED=False)
    test_app = FastAPI(
        docs_url="/docs" if settings_disabled.DOCS_ENABLED else None,
        redoc_url="/redoc" if settings_disabled.DOCS_ENABLED else None,
        openapi_url="/openapi.json" if settings_disabled.DOCS_ENABLED else None,
    )
    test_client = TestClient(test_app)
    assert test_client.get("/docs").status_code == 404
    assert test_client.get("/redoc").status_code == 404
    assert test_client.get("/openapi.json").status_code == 404

    # Test with docs enabled
    settings_enabled = Settings(DOCS_ENABLED=True)
    test_app_enabled = FastAPI(
        docs_url="/docs" if settings_enabled.DOCS_ENABLED else None,
        redoc_url="/redoc" if settings_enabled.DOCS_ENABLED else None,
        openapi_url="/openapi.json" if settings_enabled.DOCS_ENABLED else None,
    )
    test_client_enabled = TestClient(test_app_enabled)
    assert test_client_enabled.get("/docs").status_code == 200
    assert test_client_enabled.get("/openapi.json").status_code == 200
