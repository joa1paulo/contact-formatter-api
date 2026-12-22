"""Shared pytest fixtures for unit and integration tests."""

import pytest
from fastapi.testclient import TestClient

from br_contact_formatter.config.settings import Settings
from br_contact_formatter.main import create_app
from br_contact_formatter.security.session import SESSION_COOKIE_NAME, create_session_cookie


@pytest.fixture
def test_settings() -> Settings:
    """Provide isolated test settings without relying on host environment."""
    return Settings(
        _env_file=None,
        PORT=8000,
        LOG_LEVEL="WARNING",
        ADMIN_USERNAME="admin",
        ADMIN_PASSWORD="test-admin-password-1234",
        SESSION_SECRET_KEY="test-session-secret-key-with-at-least-32-chars",
        MAX_UPLOAD_MB=10,
        MAX_LINHAS=10_000,
        SPOOL_RAM_MB=2,
        R2_BUCKET_NAME="",
        R2_ACCESS_KEY_ID="",
        R2_SECRET_ACCESS_KEY="",
        R2_ACCOUNT_ID="",
        R2_ENDPOINT_URL="",
    )


@pytest.fixture
def client(test_settings: Settings) -> TestClient:
    """Provide an unauthenticated FastAPI TestClient."""
    app = create_app(settings=test_settings)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth_client(test_settings: Settings) -> TestClient:
    """Provide an authenticated FastAPI TestClient with a valid admin session cookie."""
    app = create_app(settings=test_settings)
    cookie_value = create_session_cookie(
        test_settings.admin_username,
        test_settings.session_secret_key,
    )
    with TestClient(app, cookies={SESSION_COOKIE_NAME: cookie_value}) as test_client:
        yield test_client
