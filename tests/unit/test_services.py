"""Unit tests for phone and currency orchestration services."""

import zipfile

import pytest

from br_contact_formatter.domain.models import ProcessingSummary
from br_contact_formatter.exceptions.domain_errors import BadRequestError, RowLimitExceededError
from br_contact_formatter.services.currency_service import process_currency
from br_contact_formatter.services.phone_service import process_contacts


def test_process_contacts_with_file_and_with_tag_summary() -> None:
    contacted_csv = b"Nome,WhatsApp\nAlice Exemplo,5511900001001\n"
    primary_csv = (
        b"Telefone\n5511900001001\n(11) 90000-1002\n5511900001002\n(34) 3234-5678\n999999999999999\n"
    )

    zip_file, stats = process_contacts(primary_csv, contacted_source=contacted_csv, export_format="txt")
    try:
        assert stats["primary"] == {
            "total": 5,
            "new": 1,
            "already_contacted_removed": 1,
            "landlines": 1,
            "invalid": 1,
            "duplicates": 1,
            "merged": 2,
        }
        assert stats["contacted"]["source_tag"] is None
        with zipfile.ZipFile(zip_file) as zf:
            assert sorted(zf.namelist()) == ["fixos.csv", "invalidos.csv", "mesclados.txt", "novos.txt"]
            assert zf.read("novos.txt").decode() == "5511900001002\n"
    finally:
        zip_file.close()

    # Cross-referencing with an already-loaded saved tag summary
    tag_summary = ProcessingSummary(total=1, valid={"+5511900001001": "Alice Exemplo"})
    zip_tag, tag_stats = process_contacts(
        primary_csv,
        contacted_summary=tag_summary,
        contacted_tag="clientes-vip",
        export_format="csv",
    )
    try:
        assert tag_stats["primary"]["new"] == 1
        assert tag_stats["contacted"]["source_tag"] == "clientes-vip"
    finally:
        zip_tag.close()


def test_process_contacts_rejects_both_contacted_sources_and_enforces_row_limit() -> None:
    with pytest.raises(BadRequestError):
        process_contacts(
            b"Telefone\n5511900001002\n",
            contacted_source=b"Telefone\n5511900001001\n",
            contacted_summary=ProcessingSummary(total=1, valid={"+5511900001001": ""}),
        )

    with pytest.raises(RowLimitExceededError):
        process_contacts(
            b"Telefone\n5511900001002\n5511900001001\n5511900001004\n",
            contacted_source=b"Telefone\n5511900001001\n",
            max_rows=3,
        )


def test_process_currency_service_formats_and_enforces_limit() -> None:
    out, stats = process_currency(b"Item;Valor\nA;10.5\nB;R$ 20,00\n", column_index=1, max_rows=10)
    try:
        assert stats == {"total": 2, "formatted": 2, "invalid": 0}
    finally:
        out.close()

    with pytest.raises(RowLimitExceededError):
        process_currency(b"Item;Valor\nA;10.5\nB;20\n", column_index=1, max_rows=1)
