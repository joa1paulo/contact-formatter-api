"""Integration tests for POST /api/preview."""

from fastapi.testclient import TestClient

from br_contact_formatter.config.settings import Settings
from br_contact_formatter.main import create_app
from br_contact_formatter.security.session import SESSION_COOKIE_NAME, create_session_cookie


def test_preview_csv_returns_detected_columns(auth_client: TestClient) -> None:
    resp = auth_client.post(
        "/api/preview",
        files={"file": ("contatos.csv", b"Nome;WhatsApp;Valor\nAna;5511900001001;R$ 150,00\n", "text/csv")},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["empty"] is False
    assert body["delimiter"] == ";"
    assert body["phone_column"] == 1
    assert body["name_column"] == 0
    assert body["currency_column"] == 2
    assert body["total_rows"] == 1


def test_preview_rejects_unsupported_binary_file(auth_client: TestClient) -> None:
    resp = auth_client.post(
        "/api/preview",
        files={"file": ("doc.pdf", b"%PDF-1.4\x00\x01\x02binary", "application/pdf")},
    )

    assert resp.status_code == 400
    assert resp.json()["status"] == 400


def test_preview_rejects_oversized_upload_with_413(test_settings: Settings) -> None:
    tiny = test_settings.model_copy(update={"max_upload_mb": 1})
    app = create_app(settings=tiny)
    cookie = create_session_cookie(tiny.admin_username, tiny.session_secret_key)
    with TestClient(app, cookies={SESSION_COOKIE_NAME: cookie}) as c:
        resp = c.post(
            "/api/preview",
            files={"file": ("big.csv", b"a" * (1024 * 1024 + 10), "text/csv")},
        )
        assert resp.status_code == 413
        assert resp.json()["status"] == 413
