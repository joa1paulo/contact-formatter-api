"""Streaming exporters for formatted contact ZIP bundles and BRL currency CSVs."""

import csv
import io
import tempfile
import zipfile
from collections.abc import Iterable
from typing import BinaryIO, TextIO

from br_contact_formatter.domain.currency import format_brl, parse_currency_value
from br_contact_formatter.domain.merger import MergeResult
from br_contact_formatter.domain.models import DiscardedRow
from br_contact_formatter.exceptions.domain_errors import (
    BadRequestError,
    InvalidColumnError,
    RowLimitExceededError,
)
from br_contact_formatter.io.analyzer import analyze_spreadsheet, detect_currency_column


def _strip_plus(number: str, *, include_plus: bool) -> str:
    return number if include_plus else number.lstrip("+")


def write_contacts(
    output: TextIO,
    pairs: Iterable[tuple[str, str]],
    export_format: str,
    *,
    include_plus: bool = False,
) -> None:
    """Write normalized contacts as CSV (nome,numero) or TXT (one number per line)."""
    if export_format == "txt":
        for number, _ in pairs:
            output.write(_strip_plus(number, include_plus=include_plus) + "\n")
        return

    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["nome", "numero"])
    for number, name in pairs:
        writer.writerow([name, _strip_plus(number, include_plus=include_plus)])


def write_discarded(output: TextIO, items: Iterable[DiscardedRow]) -> None:
    """Write landline or invalid contacts with diagnostic reasons."""
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["nome", "original", "motivo"])
    for item in items:
        writer.writerow([item.name, item.original, item.reason])


def write_contacts_zip(
    merge_result: MergeResult,
    export_format: str,
    include_merged: bool,
    destination: BinaryIO,
) -> None:
    """Stream contact lists directly into a compressed ZIP archive."""
    if export_format not in ("csv", "txt"):
        raise BadRequestError("Formato de exportação deve ser 'csv' ou 'txt'.")

    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:

        def add_entry(filename: str, writer_fn) -> None:
            with archive.open(filename, "w") as raw_entry:
                with io.TextIOWrapper(raw_entry, encoding="utf-8", newline="") as text_entry:
                    writer_fn(text_entry)

        if include_merged:
            add_entry(
                f"mesclados.{export_format}",
                lambda out: write_contacts(out, merge_result.iter_merged(), export_format),
            )
        add_entry(
            f"novos.{export_format}",
            lambda out: write_contacts(out, merge_result.iter_new(), export_format),
        )
        add_entry(
            "fixos.csv",
            lambda out: write_discarded(out, merge_result.iter_landlines()),
        )
        add_entry(
            "invalidos.csv",
            lambda out: write_discarded(out, merge_result.iter_invalid()),
        )


def format_currency_stream(
    source: str | bytes | bytearray | BinaryIO,
    *,
    column_index: int | None = None,
    max_rows: int | None = None,
    spool_ram_bytes: int = 8 * 1024 * 1024,
) -> tuple[tempfile.SpooledTemporaryFile[bytes], dict[str, int]]:
    """Format one BRL currency column while preserving all other columns and original delimiter."""
    analysis = analyze_spreadsheet(source)
    output = tempfile.SpooledTemporaryFile(max_size=spool_ram_bytes, mode="w+b")
    if analysis is None:
        return output, {"total": 0, "formatted": 0, "invalid": 0}

    try:
        idx = (
            detect_currency_column(analysis)
            if column_index is None or column_index < 0
            else column_index
        )
        if idx is None or not (0 <= idx < analysis.ncols):
            raise InvalidColumnError(
                "Selecione uma coluna válida com valores em reais na prévia do arquivo."
            )

        out_delimiter = analysis.detail if analysis.file_format == "csv" else ","
        text_wrapper = io.TextIOWrapper(output, encoding="utf-8-sig", newline="")
        total = formatted = invalid = 0
        try:
            writer = csv.writer(text_wrapper, delimiter=out_delimiter, lineterminator="\n")
            if analysis.has_header:
                writer.writerow(analysis.header)

            for row in analysis.iter_rows():
                total += 1
                if max_rows is not None and total > max_rows:
                    limit_br = f"{max_rows:,}".replace(",", ".")
                    raise RowLimitExceededError(
                        f"O arquivo passa do limite de {limit_br} linhas por processamento. "
                        "Divida em partes menores."
                    )

                row_copy = list(row)
                if idx >= len(row_copy):
                    invalid += 1
                else:
                    parsed = parse_currency_value(row_copy[idx])
                    if parsed is None:
                        invalid += 1
                    else:
                        row_copy[idx] = format_brl(parsed[0])
                        formatted += 1
                writer.writerow(row_copy)

            text_wrapper.flush()
        finally:
            text_wrapper.detach()

        output.seek(0)
        return output, {"total": total, "formatted": formatted, "invalid": invalid}
    except BaseException:
        output.close()
        raise
    finally:
        analysis.close()
