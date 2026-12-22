"""Integration tests for standardized global exception handling."""

from fastapi import Query
from fastapi.testclient import TestClient

from br_contact_formatter.config.settings import Settings
from br_contact_formatter.exceptions.domain_errors import (
    BadRequestError,
    FileTooLargeError,
    IncompatibleKeyError,
    R2NotConfiguredError,
    TagNotFoundError,
)
from br_contact_formatter.main import create_app
from br_contact_formatter.security.session import SESSION_COOKIE_NAME, create_session_cookie


def _app_with_error_routes(test_settings: Settings) -> TestClient:
    app = create_app(settings=test_settings)

    @app.get("/api/_test/400")
    def trigger_400() -> None:
        raise BadRequestError("Arquivo inválido.")

    @app.get("/api/_test/404")
    def trigger_404() -> None:
        raise TagNotFoundError("A tag 'vip' não possui dados.")

    @app.get("/api/_test/409")
    def trigger_409() -> None:
        raise IncompatibleKeyError("Chave incompatível na tag.")

    @app.get("/api/_test/413")
    def trigger_413() -> None:
        raise FileTooLargeError("Arquivo acima do limite.")

    @app.get("/api/_test/422")
    def trigger_422(limit: int = Query(..., ge=1)) -> dict[str, int]:
        return {"limit": limit}

    @app.get("/api/_test/500")
    def trigger_500() -> None:
        raise RuntimeError("sensitive internal stack details")

    @app.get("/api/_test/503")
    def trigger_503() -> None:
        raise R2NotConfiguredError("R2 não configurado.")

    cookie = create_session_cookie(test_settings.admin_username, test_settings.session_secret_key)
    return TestClient(app, raise_server_exceptions=False, cookies={SESSION_COOKIE_NAME: cookie})


def test_domain_and_http_errors_follow_error_response_contract(test_settings: Settings) -> None:
    with _app_with_error_routes(test_settings) as client:
        cases = [
            ("/api/_test/400", 400, "Bad Request", "Arquivo inválido."),
            ("/api/_test/404", 404, "Not Found", "A tag 'vip' não possui dados."),
            ("/api/_test/409", 409, "Conflict", "Chave incompatível na tag."),
            ("/api/_test/413", 413, "Content Too Large", "Arquivo acima do limite."),
            ("/api/_test/503", 503, "Service Unavailable", "R2 não configurado."),
            ("/api/route-that-does-not-exist", 404, "Not Found", "Not Found"),
        ]
        for path, expected_status, expected_error, expected_message in cases:
            resp = client.get(path)
            assert resp.status_code == expected_status, (path, resp.text)
            body = resp.json()
            assert body["status"] == expected_status
            assert body["error"] == expected_error
            assert body["message"] == expected_message
            assert body["path"] == path
            assert body["timestamp"].endswith("Z")
            assert body["field_errors"] == {}


def test_validation_error_returns_422_with_field_errors(test_settings: Settings) -> None:
    with _app_with_error_routes(test_settings) as client:
        resp = client.get("/api/_test/422?limit=0")
        assert resp.status_code == 422
        body = resp.json()
        assert body["status"] == 422
        assert body["path"] == "/api/_test/422"
        assert "limit" in body["field_errors"]


def test_unexpected_exception_returns_safe_500_without_leaking_details(
    test_settings: Settings,
) -> None:
    with _app_with_error_routes(test_settings) as client:
        resp = client.get("/api/_test/500")
        assert resp.status_code == 500
        body = resp.json()
        assert body["status"] == 500
        assert body["error"] == "Internal Server Error"
        assert "sensitive internal stack details" not in body["message"]
