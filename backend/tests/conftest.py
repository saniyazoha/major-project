import pytest
import os
import sys

# Ensure backend root is on sys.path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from fastapi.testclient import TestClient
from app.main import app


@pytest.fixture
def client():
    return TestClient(app)

@pytest.fixture(autouse=True)
def reset_generation_state_between_tests():
    """Ensure circuit breaker, concurrency coordinator, usage tracking,
    Ask AI coordinator, student question limiter, and job coordinator are clean before and after every test.
    """
    try:
        from app.services.generation_service import (
            default_circuit_breaker,
            default_groq_coordinator,
            default_usage_tracker,
            default_ask_ai_coordinator,
            default_student_limiter,
        )
        from app.services.job_service import default_job_coordinator
        default_circuit_breaker.reset()
        default_groq_coordinator.reset()
        default_usage_tracker.clear()
        default_ask_ai_coordinator.reset()
        default_student_limiter.reset()
        default_job_coordinator.reset()
    except ImportError:
        pass
    yield
    try:
        from app.services.generation_service import (
            default_circuit_breaker,
            default_groq_coordinator,
            default_usage_tracker,
            default_ask_ai_coordinator,
            default_student_limiter,
        )
        from app.services.job_service import default_job_coordinator
        default_circuit_breaker.reset()
        default_groq_coordinator.reset()
        default_usage_tracker.clear()
        default_ask_ai_coordinator.reset()
        default_student_limiter.reset()
        default_job_coordinator.reset()
    except ImportError:
        pass
