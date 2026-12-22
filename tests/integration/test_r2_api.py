"""Integration tests for /api/r2/* endpoints."""

from pathlib import Path

from fastapi.testclient import TestClient

from br_contact_formatter.config.settings import Settings
from br_contact_formatter.exceptions.domain_errors import IncompatibleKeyError, TagNotFoundError
from br_contact_formatter.main import create_app
from br_contact_formatter.security.session import SESSION_COOKIE_NAME, create_session_cookie


def test_r2_endpoints_return_503_when_unconfigured(auth_client: TestClient) -> None:
    resp = auth_client.get("/api/r2/tags")
    assert resp.status_code == 503
    assert resp.json()["status"] == 503


def test_r2_save_preview_download_and_compaction_flow(test_settings: Settings) -> None:
    compacted: list[str] = []

    class StubR2Repo:
        def list_tags(self) -> list[str]:
            return ["clientes-vip"]

        def save_result(self, file_obj, tag: str, file_type: str, *, has_header: bool = True) -> dict:
            return {
                "tag": "clientes-vip",
                "object_key": "tags/clientes-vip/lote_1.parquet",
                "compaction_needed": True,
            }

        def compact_tag(self, slug: str) -> bool:
            compacted.append(slug)
            return True

        def preview_tag(self, slug: str, *, limit: int = 20) -> dict:
            if slug == "missing":
                raise TagNotFoundError("Tag não encontrada.")
            if slug == "conflict":
                raise IncompatibleKeyError("Chave incompatível.")
            return {
                "tag": slug,
                "columns": ["nome", "numero"],
                "rows": [["Ana", "5511900001001"]],
                "key_column": "telefone",
            }

        def export_tag_csv(self, slug: str, destination: str) -> str:
            Path(destination).write_text(
                "nome,numero\nAna,5511900001001\n",
                encoding="utf-8",
                newline="\n",
            )
            return destination

    app = create_app(settings=test_settings, r2_repository=StubR2Repo())
    cookie = create_session_cookie(test_settings.admin_username, test_settings.session_secret_key)
    with TestClient(app, cookies={SESSION_COOKIE_NAME: cookie}) as c:
        assert c.get("/api/r2/tags").json() == {"tags": ["clientes-vip"]}

        save_resp = c.post(
            "/api/r2/save",
            files={"file": ("res.csv", b"nome,numero\nAna,5511900001001\n", "text/csv")},
            data={"tag": "Clientes VIP", "file_type": "csv", "has_header": "true"},
        )
        assert save_resp.status_code == 200
        assert save_resp.json()["compaction_scheduled"] is True
        assert compacted == ["clientes-vip"]

        prev = c.get("/api/r2/tags/clientes-vip/preview")
        assert prev.status_code == 200
        assert prev.json()["rows"] == [["Ana", "5511900001001"]]

        assert c.get("/api/r2/tags/missing/preview").status_code == 404
        assert c.get("/api/r2/tags/conflict/preview").status_code == 409

        dl = c.get("/api/r2/tags/clientes-vip/download")
        assert dl.status_code == 200
        assert dl.text == "nome,numero\nAna,5511900001001\n"
