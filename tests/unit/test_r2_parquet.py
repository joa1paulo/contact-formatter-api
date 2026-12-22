"""Unit tests for R2 tag slugs, CSV/ZIP Parquet normalization, DuckDB deduplication and compaction."""

import csv
import io
import zipfile
from pathlib import Path

import duckdb
import pytest

from br_contact_formatter.exceptions.domain_errors import BadRequestError
from br_contact_formatter.storage.duckdb_engine import (
    PHONE_KEY_NAME,
    create_batch_parquet,
    deduplicated_query,
    read_key_columns,
)
from br_contact_formatter.storage.r2_repository import (
    extract_contacts_summary_from_parquet,
    normalize_columns,
    normalize_csv_for_parquet,
    normalize_zip_for_parquet,
)
from br_contact_formatter.storage.tags import normalize_tag, validate_slug


def test_tag_slug_normalization_and_validation() -> None:
    assert normalize_tag("Clientes VIP 2026") == "clientes-vip-2026"
    assert normalize_tag("Ação & Vendas") == "acao-vendas"
    assert validate_slug("clientes-vip-2026") == "clientes-vip-2026"

    with pytest.raises(BadRequestError):
        normalize_tag(" !!! ")
    with pytest.raises(BadRequestError):
        normalize_tag("a" * 81)
    with pytest.raises(BadRequestError):
        validate_slug("../escape")


def test_normalize_columns_deduplicates_and_blocks_reserved() -> None:
    assert normalize_columns(["nome", "nome", "", "numero"]) == [
        "nome",
        "nome (2)",
        "Coluna 3",
        "numero",
    ]
    with pytest.raises(BadRequestError):
        normalize_columns(["nome", "__r2_dedup_key"])


def test_normalize_csv_handles_semicolon_and_headerless(tmp_path: Path) -> None:
    out_csv = str(tmp_path / "out.csv")
    semicolon = io.BytesIO("Nome;WhatsApp;Valor\nAna;5521999999999;1.234,56\n".encode("utf-8-sig"))
    cols = normalize_csv_for_parquet(semicolon, out_csv, has_header=True)
    assert cols == ["Nome", "WhatsApp", "Valor"]
    with open(out_csv, encoding="utf-8", newline="") as f:
        assert list(csv.reader(f)) == [
            ["Nome", "WhatsApp", "Valor"],
            ["Ana", "5521999999999", "1.234,56"],
        ]

    headerless_out = str(tmp_path / "headerless.csv")
    cols2 = normalize_csv_for_parquet(io.BytesIO(b"1,Ana\n2,Bia\n"), headerless_out, has_header=False)
    assert cols2 == ["Coluna 1", "Coluna 2"]


def test_normalize_zip_and_duckdb_dedup_compaction_and_summary(tmp_path: Path) -> None:
    bundle = io.BytesIO()
    with zipfile.ZipFile(bundle, "w") as zf:
        zf.writestr("novos.csv", "nome,numero\nAna,5521999999999\n")
        zf.writestr("invalidos.csv", "nome,original,motivo\nBia,abc,inválido\n")

    zip_csv = str(tmp_path / "zip.csv")
    cols, sentinel = normalize_zip_for_parquet(bundle, zip_csv)
    assert cols == ["nome", "numero", "original", "motivo"]

    conn = duckdb.connect()
    try:
        conn.execute("SET memory_limit='250MB'")

        # Batch 1 & Batch 2 with schema evolution (new column 'regiao') and updated phone row
        b1_csv = tmp_path / "b1.csv"
        b2_csv = tmp_path / "b2.csv"
        p1 = str(tmp_path / "b1.parquet")
        p2 = str(tmp_path / "b2.parquet")

        b1_csv.write_text(
            "nome,numero,__r2_phone_source\nAna,5521999999999,5521999999999\nBia,5521988887777,5521988887777\n",
            encoding="utf-8",
        )
        b2_csv.write_text(
            "nome,numero,regiao,__r2_phone_source\nAna Atualizada,5521999999999,Sul,5521999999999\n",
            encoding="utf-8",
        )
        create_batch_parquet(conn, str(b1_csv), p1, "20261117T000000000000Z_a", "2026-11-17T00:00:00+00:00")
        create_batch_parquet(conn, str(b2_csv), p2, "20261117T000001000000Z_b", "2026-11-17T00:00:01+00:00")

        rows = conn.execute(deduplicated_query(), [[p1, p2]]).fetchall()
        assert len(rows) == 2
        assert all(not desc[0].startswith("__r2_") for desc in conn.description)
        assert any(r[0] == "Ana Atualizada" and r[2] == "Sul" for r in rows)
        assert any(r[0] == "Bia" and r[2] is None for r in rows)

        # Compaction preserves __r2_* metadata and merges cleanly with a 3rd batch
        consolidated = str(tmp_path / "consolidado.parquet")
        conn.execute(
            f"COPY ({deduplicated_query(include_metadata=True)}) TO ? (FORMAT PARQUET, COMPRESSION ZSTD)",
            [[p1, p2], consolidated],
        )
        assert read_key_columns(conn, consolidated) == {PHONE_KEY_NAME}

        b3_csv = tmp_path / "b3.csv"
        p3 = str(tmp_path / "b3.parquet")
        b3_csv.write_text(
            "nome,numero,regiao,__r2_phone_source\nAna Final,5521999999999,Centro,5521999999999\n",
            encoding="utf-8",
        )
        create_batch_parquet(conn, str(b3_csv), p3, "20261117T000002000000Z_c", "2026-11-17T00:00:02+00:00")

        after = conn.execute(deduplicated_query(), [[consolidated, p3]]).fetchall()
        assert len(after) == 2
        assert any(r[0] == "Ana Final" and r[2] == "Centro" for r in after)

        # Direct tag cross-reference loads deduplicated E.164 contacts into ProcessingSummary
        summary = extract_contacts_summary_from_parquet(conn, [consolidated, p3])
        assert summary.valid == {
            "+5521999999999": "Ana Final",
            "+5521988887777": "Bia",
        }
        assert summary.landlines == []
        assert summary.invalid == []

        # Wide table without a 'nome' column still projects cleanly and skips stale invalids
        wide_csv = tmp_path / "wide.csv"
        wide_pq = str(tmp_path / "wide.parquet")
        wide_csv.write_text(
            "id,email,cidade,valor,observacoes,__r2_phone_source\n"
            "1,a@b.com,Rio,100.00,nota longa,5521977776666\n"
            "2,c@d.com,SP,200.00,invalido,abc\n",
            encoding="utf-8",
        )
        create_batch_parquet(conn, str(wide_csv), wide_pq, "wide1", "2026-11-17T00:00:04+00:00")
        wide_summary = extract_contacts_summary_from_parquet(conn, [wide_pq])
        assert wide_summary.valid == {"+5521977776666": ""}
        assert wide_summary.invalid == []

        # Verify ZIP Parquet handles null sentinel cleanly
        p_zip = str(tmp_path / "zip.parquet")
        create_batch_parquet(
            conn,
            zip_csv,
            p_zip,
            "zip1",
            "2026-11-17T00:00:03+00:00",
            null_sentinel=sentinel,
        )
        zip_rows = conn.execute(
            "SELECT numero, original, motivo FROM read_parquet(?) ORDER BY numero NULLS LAST",
            [p_zip],
        ).fetchall()
        assert zip_rows[0] == ("5521999999999", None, None)
        assert zip_rows[1] == (None, "abc", "inválido")
    finally:
        conn.close()
