"""Pytest configuration for backend tests.

Sets up required environment variables for testing authentication
and other services that require secrets at startup.
"""
import os

# Set minimal required env vars for tests that trigger auth dependencies
# These are test values only - never used for real authentication
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-for-unit-tests-32ch")

# Clear cached settings before each test module to pick up env var changes
import pytest
from unittest.mock import patch


@pytest.fixture(autouse=True)
def clear_settings_cache():
    """Clear LRU caches for settings before each test."""
    from app.core.ai_config import get_groq_settings
    from app.core.auth_config import get_auth_settings
    get_groq_settings.cache_clear()
    get_auth_settings.cache_clear()
    yield
    get_groq_settings.cache_clear()
    get_auth_settings.cache_clear()