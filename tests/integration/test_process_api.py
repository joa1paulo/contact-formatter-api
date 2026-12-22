"""Integration tests for POST /api/process (phones, tag cross-reference, and BRL currency)."""

import io
import json
import zipfile

from fastapi.testclient import TestClient

from br_contact_formatter.config.settings import Settings
from br_contact_formatter.domain.models import ProcessingSummary
from br_contact_formatter.main import create_app
from br_contact_formatter.security.session import SESSION_COOKIE_NAME, create_session_cookie


def test_process_contacts_with_override_phone_column(auth_client: TestClient) -> None:
    csv_data = (
        b"Nome,Telefone Fixo,WhatsApp\n"
        b"Ana,(34) 3234-5678,5511900001001\n"
        b"Bia,(34) 3234-9999,5511900001002\n"
    )
    resp = auth_client.post(
        "/api/process",
        files={"primary_file": ("lista.csv", csv_data, "text/csv")},
        data={"export_format": "csv", "currency_column": "-1", "phone_column": "1"},
    )

    assert resp.status_code == 200
    stats = json.loads(resp.headers["x-statistics"])
    assert stats["primary"]["new"] == 0
    assert stats["primary"]["landlines"] == 2
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        assert "fixos.csv" in zf.namelist()


def test_process_contacts_cross_referenced_with_saved_r2_tag(test_settings: Settings) -> None:
    class StubR2Repo:
        def load_tag_contacts_summary(self, slug: str, *, max_rows=None) -> ProcessingSummary:
            assert slug == "clientes-vip"
            return ProcessingSummary(total=1, valid={"+5511900001001": "Alice Exemplo"})

    app = create_app(settings=test_settings, r2_repository=StubR2Repo())
    cookie = create_session_cookie(test_settings.admin_username, test_settings.session_secret_key)
    with TestClient(app, cookies={SESSION_COOKIE_NAME: cookie}) as c:
        resp = c.post(
            "/api/process",
            files={
                "primary_file": (
                    "nova.csv",
                    b"Nome,Telefone\nAlice Exemplo,5511900001001\nCarlos,5511900001002\n",
                    "text/csv",
                )
            },
            data={"export_format": "txt", "currency_column": "-1", "contacted_tag": "clientes-vip"},
        )

        assert resp.status_code == 200
        stats = json.loads(resp.headers["x-statistics"])
        assert stats["primary"]["new"] == 1
        assert stats["primary"]["already_contacted_removed"] == 1
        assert stats["contacted"]["source_tag"] == "clientes-vip"
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            assert zf.read("novos.txt").decode() == "5511900001002\n"
            assert "mesclados.txt" in zf.namelist()


def test_process_currency_preserves_semicolon_and_returns_statistics(auth_client: TestClient) -> None:
    csv_data = b'Produto;Valor\nCaneta;"R$ 1.234,56"\nCaderno;10.5\n'
    resp = auth_client.post(
        "/api/process",
        files={"primary_file": ("vendas.csv", csv_data, "text/csv")},
        data={"export_format": "csv", "currency_column": "1"},
    )

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    stats = json.loads(resp.headers["x-statistics"])
    assert stats == {"total": 2, "formatted": 2, "invalid": 0}
    lines = resp.content.decode("utf-8-sig").splitlines()
    assert lines == ["Produto;Valor", "Caneta;1.234,56", "Caderno;10,50"]
