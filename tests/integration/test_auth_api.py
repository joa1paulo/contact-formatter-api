"""Integration tests for admin login, logout, and auth middleware."""

from fastapi.testclient import TestClient

from br_contact_formatter.config.settings import Settings
from br_contact_formatter.main import create_app
from br_contact_formatter.security.session import SESSION_COOKIE_NAME


def test_unauthenticated_page_redirects_to_login(client: TestClient) -> None:
    resp = client.get("/", follow_redirects=False)

    assert resp.status_code == 303
    assert resp.headers["location"] == "/login"


def test_unauthenticated_api_returns_401_error_response(client: TestClient) -> None:
    resp = client.get("/api/anything")

    assert resp.status_code == 401
    body = resp.json()
    assert body["status"] == 401
    assert body["error"] == "Unauthorized"
    assert body["path"] == "/api/anything"


def test_login_with_invalid_credentials_redirects_with_error(client: TestClient) -> None:
    resp = client.post(
        "/login",
        data={"username": "admin", "password": "wrong-password"},
        follow_redirects=False,
    )

    assert resp.status_code == 303
    assert resp.headers["location"] == "/login?erro=1"


def test_login_success_sets_httponly_cookie_and_respects_proxy_https(
    client: TestClient,
    test_settings: Settings,
) -> None:
    resp = client.post(
        "/login",
        data={"username": "admin", "password": test_settings.admin_password},
        headers={"X-Forwarded-Proto": "https"},
        follow_redirects=False,
    )

    assert resp.status_code == 303
    assert resp.headers["location"] == "/"
    set_cookie = resp.headers["set-cookie"]
    assert f"{SESSION_COOKIE_NAME}=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=strict" in set_cookie
    assert "Secure" in set_cookie


def test_logout_clears_session_cookie(auth_client: TestClient) -> None:
    resp = auth_client.post("/logout", follow_redirects=False)

    assert resp.status_code == 303
    assert resp.headers["location"] == "/login"
    assert f"{SESSION_COOKIE_NAME}=" in resp.headers["set-cookie"]


def test_login_returns_503_when_admin_secrets_are_not_configured() -> None:
    unconfigured = Settings(_env_file=None, ADMIN_PASSWORD="", SESSION_SECRET_KEY="")
    app = create_app(settings=unconfigured)
    with TestClient(app) as c:
        resp = c.post("/login", data={"username": "admin", "password": "any"})
        assert resp.status_code == 503
        assert "ADMIN_PASSWORD" in resp.text
