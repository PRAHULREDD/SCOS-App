"""
conftest.py — Shared test configuration for SCOS test suite.

Both test_main.py and test_phase2.py override app.dependency_overrides[get_db].
They use the SAME sqlite test database so module-level overrides don't conflict.
The per-test setup_db fixture (defined in each file) handles create_all/drop_all.
"""
import pytest
from app.core.limiter import limiter


@pytest.fixture(autouse=True)
def reset_rate_limiter():
    """Reset in-memory rate limiter buckets before each test so tests stay isolated."""
    if hasattr(limiter, "_storage") and limiter._storage is not None:
        limiter._storage.reset()
    yield
