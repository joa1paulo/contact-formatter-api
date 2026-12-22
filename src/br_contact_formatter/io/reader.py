"""Low-memory streaming readers for CSV (UTF-8/UTF-16/cp1252) and XLSX spreadsheets."""

import codecs
import csv
import io
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import BinaryIO

from br_contact_formatter.exceptions.domain_errors import UnsupportedFileError

CHUNK_SIZE = 1 << 20  # 1 MB


@dataclass
class TabularStream:
    """Streaming abstraction over a CSV or XLSX file."""

    rows: Iterator[list[str]]
    file_format: str  # "csv" | "xlsx"
    detail: str  # delimiter for CSV, sheet title for XLSX
    estimate_total: Callable[[], int | None]
    close: Callable[[], None]


def detect_delimiter(sample_text: str) -> str:
    """Detect delimiter (comma, semicolon, or tab) from the first non-empty line."""
    line = next((row for row in sample_text.splitlines() if row.strip()), "")
    counts = {",": 0, ";": 0, "\t": 0}
    in_quotes = False
    for char in line:
        if char == '"':
            in_quotes = not in_quotes
        elif not in_quotes and char in counts:
            counts[char] += 1
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else ","


def open_binary(source: str | bytes | bytearray | BinaryIO) -> BinaryIO:
    """Return a binary stream rewound to offset 0."""
    if isinstance(source, str):
        return io.BytesIO(source.encode("utf-8"))
    if isinstance(source, (bytes, bytearray)):
        return io.BytesIO(source)
    source.seek(0)
    return source


def _detect_encoding(stream: BinaryIO) -> str:
    """Stream through the file in 1 MB chunks to detect UTF-16, UTF-8, or cp1252."""
    head = stream.read(4)
    stream.seek(0)
    if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return "utf-16"

    decoder = codecs.getincrementaldecoder("utf-8")()
    try:
        while chunk := stream.read(CHUNK_SIZE):
            decoder.decode(chunk)
        decoder.decode(b"", final=True)
        encoding = "utf-8-sig"
    except UnicodeDecodeError:
        encoding = "cp1252"
    stream.seek(0)
    return encoding


def _iter_text_lines(stream: BinaryIO, encoding: str) -> Iterator[str]:
    """Yield lines decoded incrementally in 1 MB chunks without loading the whole file."""
    decoder = codecs.getincrementaldecoder(encoding)(errors="replace")
    remainder = ""
    while True:
        chunk = stream.read(CHUNK_SIZE)
        remainder += decoder.decode(chunk, final=not chunk)
        parts = remainder.split("\n")
        remainder = parts.pop()
        for part in parts:
            yield part + "\n"
        if not chunk:
            break
    if remainder:
        yield remainder


def _cell_to_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _open_csv_stream(stream: BinaryIO) -> TabularStream:
    encoding = _detect_encoding(stream)
    head = stream.read(65536)
    stream.seek(0)
    delimiter = detect_delimiter(head.decode(encoding, errors="ignore"))

    def rows() -> Iterator[list[str]]:
        try:
            for row in csv.reader(_iter_text_lines(stream, encoding), delimiter=delimiter):
                if row and any(cell.strip() for cell in row):
                    yield row
        except csv.Error as exc:
            raise UnsupportedFileError(f"Não foi possível ler o CSV: {exc}") from exc

    def estimate_total() -> int:
        stream.seek(0)
        count = 0
        while chunk := stream.read(CHUNK_SIZE):
            count += chunk.count(b"\n")
        return count

    return TabularStream(rows(), "csv", delimiter, estimate_total, lambda: None)


def _open_xlsx_stream(stream: BinaryIO) -> TabularStream:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise UnsupportedFileError(
            "Leitura de .xlsx indisponível neste servidor (openpyxl não instalado)."
        ) from exc

    try:
        workbook = load_workbook(stream, read_only=True, data_only=True)
        sheet = workbook.worksheets[0]
    except Exception as exc:
        raise UnsupportedFileError(
            "Não foi possível abrir o .xlsx (arquivo corrompido ou protegido por senha)."
        ) from exc

    def rows() -> Iterator[list[str]]:
        try:
            for row in sheet.iter_rows(values_only=True):
                cells = [_cell_to_text(cell) for cell in row]
                if any(cell.strip() for cell in cells):
                    yield cells
        except Exception as exc:
            raise UnsupportedFileError(
                "Não foi possível ler a planilha (arquivo corrompido)."
            ) from exc
        finally:
            workbook.close()

    return TabularStream(rows(), "xlsx", sheet.title, lambda: sheet.max_row, workbook.close)


def open_tabular_stream(source: str | bytes | bytearray | BinaryIO) -> TabularStream:
    """Inspect magic bytes and open a streaming CSV or XLSX reader."""
    stream = open_binary(source)
    signature = stream.read(8)
    stream.seek(0)

    if signature.startswith(b"PK\x03\x04"):
        return _open_xlsx_stream(stream)
    if signature.startswith(b"\xd0\xcf\x11\xe0"):
        raise UnsupportedFileError(
            "Arquivo .xls antigo ou protegido por senha. Salve como .xlsx ou .csv e envie de novo."
        )

    probe = stream.read(4096)
    stream.seek(0)
    if b"\x00" in probe and probe[:2] not in (b"\xff\xfe", b"\xfe\xff"):
        raise UnsupportedFileError(
            "Formato de arquivo não suportado. Envie uma planilha .csv ou .xlsx."
        )
    return _open_csv_stream(stream)
