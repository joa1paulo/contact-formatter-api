"""Integration tests for web UI templates and public static assets."""

from fastapi.testclient import TestClient


def test_login_page_and_static_assets_are_public(client: TestClient) -> None:
    login_resp = client.get("/login")
    assert login_resp.status_code == 200
    assert "logo.svg" in login_resp.text
    assert 'name="username"' in login_resp.text

    css_resp = client.get("/static/css/styles.css")
    assert css_resp.status_code == 200
    assert "--accent: #ff641f" in css_resp.text

    js_resp = client.get("/static/js/app.js")
    assert js_resp.status_code == 200
    assert "/api/process" in js_resp.text

    logo_resp = client.get("/static/assets/logo.svg")
    assert logo_resp.status_code == 200
    assert "image/svg+xml" in logo_resp.headers["content-type"]


def test_dashboard_renders_all_three_conversational_tabs(auth_client: TestClient) -> None:
    resp = auth_client.get("/")

    assert resp.status_code == 200
    assert "Limpar telefones" in resp.text
    assert "Formatar valores (R$)" in resp.text
    assert "Listas salvas" in resp.text
    assert "Cruzar com uma lista salva" in resp.text
    assert "logo.svg" in resp.text
