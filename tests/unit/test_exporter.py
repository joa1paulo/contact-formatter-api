"""Unit tests for streaming ZIP, CSV, TXT, and BRL currency exporters."""

import csv
import io
import zipfile

import pytest

from br_contact_formatter.domain.merger import merge_summaries
from br_contact_formatter.exceptions.domain_errors import (
    BadRequestError,
    InvalidColumnError,
    RowLimitExceededError,
)
from br_contact_formatter.io.analyzer import process_contacts_stream
from br_contact_formatter.io.exporter import (
    format_currency_stream,
    write_contacts,
    write_contacts_zip,
)


def test_write_contacts_csv_and_txt() -> None:
    pairs = [("+5511900001001", "Alice Exemplo"), ("+5511900001004", "")]

    txt_buf = io.StringIO()
    write_contacts(txt_buf, pairs, "txt")
    assert txt_buf.getvalue() == "5511900001001\n5511900001004\n"

    csv_buf = io.StringIO()
    write_contacts(csv_buf, pairs, "csv")
    assert csv_buf.getvalue() == "nome,numero\nAlice Exemplo,5511900001001\n,5511900001004\n"


def test_write_contacts_zip_with_and_without_merged() -> None:
    contacted = process_contacts_stream("Nome,WhatsApp\nAlice Exemplo,5511900001001\n")
    primary = process_contacts_stream(
        "Telefone\n5511900001001\n5511900001004\n(34) 3234-5678\nabc\n"
    )
    merged = merge_summaries(contacted, primary)

    with_merged = io.BytesIO()
    write_contacts_zip(merged, "txt", True, with_merged)
    with zipfile.ZipFile(with_merged) as zf:
        assert zf.namelist() == ["mesclados.txt", "novos.txt", "fixos.csv", "invalidos.csv"]
        assert zf.read("novos.txt").decode() == "5511900001004\n"
        assert "telefone fixo" in zf.read("fixos.csv").decode()
        assert "sem dígitos" in zf.read("invalidos.csv").decode()

    without_merged = io.BytesIO()
    write_contacts_zip(merged, "csv", False, without_merged)
    with zipfile.ZipFile(without_merged) as zf:
        assert zf.namelist() == ["novos.csv", "fixos.csv", "invalidos.csv"]

    with pytest.raises(BadRequestError):
        write_contacts_zip(merged, "xml", False, io.BytesIO())


def test_format_currency_preserves_semicolon_delimiter_and_enforces_row_limit() -> None:
    semicolon_csv = (
        'Produto;Valor;Quantidade\n'
        'Caneta;"R$ 1.234,56";2\n'
        'Caderno;"10,5";3\n'
        'Outro;indefinido;4\n'
    )
    out, stats = format_currency_stream(semicolon_csv, column_index=1)
    try:
        raw_text = out.read().decode("utf-8-sig")
        assert ";" in raw_text.splitlines()[0]
        rows = list(csv.reader(io.StringIO(raw_text), delimiter=";"))
        assert rows == [
            ["Produto", "Valor", "Quantidade"],
            ["Caneta", "1.234,56", "2"],
            ["Caderno", "10,50", "3"],
            ["Outro", "indefinido", "4"],
        ]
        assert stats == {"total": 3, "formatted": 2, "invalid": 1}
    finally:
        out.close()

    with pytest.raises(RowLimitExceededError):
        format_currency_stream(semicolon_csv, column_index=1, max_rows=2)

    with pytest.raises(InvalidColumnError):
        format_currency_stream(semicolon_csv, column_index=9)
