"""Unit tests for streaming CSV/XLSX reading, analysis, preview, and contact processing."""

import io

import pytest
from openpyxl import Workbook

from br_contact_formatter.exceptions.domain_errors import (
    InvalidColumnError,
    RowLimitExceededError,
    UnsupportedFileError,
)
from br_contact_formatter.io.analyzer import build_preview, process_contacts_stream
from br_contact_formatter.io.reader import CHUNK_SIZE, detect_delimiter


def _make_xlsx(rows: list[list[object]], *, extra_sheet: bool = False) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Contatos"
    for row in rows:
        ws.append(row)
    if extra_sheet:
        wb.create_sheet("Outra").append(["lixo", "lixo"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_detect_delimiter_ignores_quoted_commas() -> None:
    sample = 'Nome;WhatsApp;Etapa\n"Silva, João";5511900001001;Novo\n'
    assert detect_delimiter(sample) == ";"
    assert detect_delimiter("a,b,c\n1;2;3") == ","
    assert detect_delimiter("Nome\tTelefone\nAna\t5511900001001\n") == "\t"
    assert detect_delimiter("5511900001001\n") == ","


def test_process_contacts_handles_encodings_delimiters_and_duplicates() -> None:
    csv_semicolon = (
        'Nome do Contato;WhatsApp do Contato;Etapa\n'
        '"Silva, João";5511900001001;Fez Contato\n'
        'Ana;(34) 99123-4567;Fez Contato\n'
    )
    summary = process_contacts_stream(csv_semicolon)
    assert list(summary.valid.items()) == [
        ("+5511900001001", "Silva, João"),
        ("+5534991234567", "Ana"),
    ]

    cp1252_bytes = "Nome;Telefone\nJosé;5511900001002\n".encode("cp1252")
    assert process_contacts_stream(cp1252_bytes).valid["+5511900001002"] == "José"

    utf16_bytes = "Nome\tTelefone\nAna\t5511900001001\n".encode("utf-16")
    assert list(process_contacts_stream(utf16_bytes).valid) == ["+5511900001001"]

    crlf_quoted = 'Nome,Telefone\r\n"Ana\nSilva",5511900001001\r\n,5511900001001\r\n'
    dup_summary = process_contacts_stream(crlf_quoted)
    assert dup_summary.duplicates == 1
    assert dup_summary.valid["+5511900001001"] == "Ana\nSilva"


def test_headerless_and_column_priority_and_manual_override() -> None:
    headerless = process_contacts_stream("5511900001001\n5511900001002\n5531900001003\n")
    assert (headerless.total, len(headerless.valid)) == (3, 3)

    two_phones = "Telefone Fixo,WhatsApp\n(34) 3234-5678,5511900001001\n"
    auto = process_contacts_stream(two_phones)
    assert list(auto.valid) == ["+5511900001001"] and not auto.landlines

    # Manual override selects column 0 (the landline column)
    override = process_contacts_stream(two_phones, phone_column=0)
    assert not override.valid and len(override.landlines) == 1

    with pytest.raises(InvalidColumnError):
        process_contacts_stream(two_phones, phone_column=9)


def test_large_multichunk_csv_preserves_accents_across_1mb_boundaries() -> None:
    total = 50_000
    text = "Nome,Telefone\n" + "".join(
        f"José Ângela {i:07d},55219{i:08d}\n" for i in range(total)
    )
    for encoding in ("utf-8", "cp1252"):
        raw = text.encode(encoding)
        assert len(raw) > CHUNK_SIZE
        summary = process_contacts_stream(raw)
        assert summary.total == total
        assert len(summary.valid) == total
        assert summary.valid["+5521900049999"] == "José Ângela 0049999"

    preview = build_preview(text.encode("utf-8"))
    assert preview["approximate"] is True
    assert abs(preview["total_rows"] - total) <= 2
    assert len(preview["rows"]) == 8


def test_xlsx_streaming_and_preview() -> None:
    workbook_bytes = _make_xlsx(
        [
            ["Nome", "Email", "Telefone", "Cidade", "Etapa"],
            ["Ana", "ana@x.com", 5511900001001, "Rio", "Fez Contato"],
            ["Bia", "bia@x.com", "(11) 90000-1002", "Niterói", "Novo"],
            ["Caio", "caio@x.com", 5511900001002.0, "Rio", "Novo"],
            ["Duda", "duda@x.com", "(34) 3234-5678", "Uberlândia", "Novo"],
            ["Eli", "eli@x.com", None, "SP", "Novo"],
        ],
        extra_sheet=True,
    )

    summary = process_contacts_stream(workbook_bytes)
    assert list(summary.valid.items()) == [
        ("+5511900001001", "Ana"),
        ("+5511900001002", "Bia"),
    ]
    assert (summary.total, summary.duplicates, len(summary.landlines), len(summary.invalid)) == (
        5,
        1,
        1,
        1,
    )

    preview = build_preview(workbook_bytes)
    assert preview["file_format"] == "xlsx"
    assert preview["sheet_name"] == "Contatos"
    assert preview["phone_column"] == 2
    assert preview["name_column"] == 0
    assert preview["approximate"] is False


def test_preview_detects_currency_column_and_empty_files() -> None:
    assert build_preview("") == {"empty": True}
    preview = build_preview('Produto,Valor\nCaneta,"R$ 1.234,56"\nCaderno,"10,5"\n')
    assert preview["currency_column"] == 1
    assert preview["has_header"] is True


def test_unsupported_files_and_row_limit_raise_clear_errors() -> None:
    for bad_bytes, snippet in [
        (b"\xd0\xcf\x11\xe0" + b"x" * 50, ".xls antigo"),
        (b"PK\x03\x04 isto nao e uma planilha", "Não foi possível abrir"),
        (b"%PDF-1.4\x00\x01\x02 binario", "não suportado"),
    ]:
        with pytest.raises(UnsupportedFileError, match=snippet):
            process_contacts_stream(bad_bytes)

    with pytest.raises(RowLimitExceededError):
        process_contacts_stream(
            "Telefone\n5511900001001\n5511900001002\n5511900001006\n",
            max_rows=2,
        )
