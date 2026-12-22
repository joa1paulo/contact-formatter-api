"""Header, phone/name/currency column detection, preview generation, and contact streaming."""

from collections.abc import Iterator
from dataclasses import dataclass
from itertools import chain, islice
from typing import BinaryIO

from br_contact_formatter.domain.currency import parse_currency_value
from br_contact_formatter.domain.models import DiscardedRow, ProcessingSummary
from br_contact_formatter.domain.phone import normalize_br_phone
from br_contact_formatter.exceptions.domain_errors import (
    InvalidColumnError,
    RowLimitExceededError,
)
from br_contact_formatter.io.reader import TabularStream, open_tabular_stream

SAMPLE_ROWS = 200

_PHONE_HEADER_KEYWORDS: tuple[tuple[str, int], ...] = (
    ("whatsapp", 0),
    ("celular", 1),
    ("telefone", 2),
    ("phone", 2),
    ("fone", 2),
    ("numero", 3),
    ("número", 3),
)

_CURRENCY_HEADER_KEYWORDS: tuple[str, ...] = (
    "valor",
    "preço",
    "preco",
    "reais",
    "saldo",
    "total",
    "custo",
    "receita",
    "amount",
    "price",
)


@dataclass
class SpreadsheetAnalysis:
    """Result of sampling the start of a spreadsheet while keeping the rest streaming."""

    file_format: str
    detail: str
    has_header: bool
    header: list[str]
    phone_idx: int
    name_idx: int | None
    ncols: int
    sample: list[list[str]]
    exhausted: bool
    stream: TabularStream

    def iter_rows(self) -> Iterator[list[str]]:
        """Yield all data rows in streaming order: sampled rows followed by remaining stream."""
        return chain(self.sample, self.stream.rows)

    def close(self) -> None:
        self.stream.close()


def _phone_header_priority(header_cell: str) -> int | None:
    normalized = header_cell.strip().lower()
    if normalized in ("tel", "tel."):
        return 2
    for keyword, priority in _PHONE_HEADER_KEYWORDS:
        if keyword in normalized:
            return priority
    return None


def analyze_spreadsheet(source: str | bytes | bytearray | BinaryIO) -> SpreadsheetAnalysis | None:
    """Sample only the beginning of a CSV/XLSX to infer headers and key columns."""
    stream = open_tabular_stream(source)
    raw_sample = list(islice(stream.rows, SAMPLE_ROWS + 1))
    if not raw_sample:
        stream.close()
        return None

    first_row = raw_sample[0]
    has_phone_keyword = any(_phone_header_priority(cell) is not None for cell in first_row)
    looks_like_data = any(normalize_br_phone(cell).status == "ok" for cell in first_row) or any(
        (parsed := parse_currency_value(cell)) is not None and parsed[1] for cell in first_row
    )
    has_header = has_phone_keyword or not looks_like_data

    header = first_row if has_header else []
    data_sample = raw_sample[1:] if has_header else raw_sample
    ncols = max(len(row) for row in raw_sample)

    def valid_phones(col_idx: int) -> int:
        return sum(
            1
            for row in data_sample[:SAMPLE_ROWS]
            if col_idx < len(row) and normalize_br_phone(row[col_idx]).status == "ok"
        )

    best_by_content = max(range(ncols), key=lambda i: (valid_phones(i), -i))
    candidates = [
        (i, prio)
        for i, cell in enumerate(header)
        if (prio := _phone_header_priority(cell)) is not None
    ]
    if candidates:
        phone_idx = min(candidates, key=lambda item: (item[1], -valid_phones(item[0]), item[0]))[0]
        if valid_phones(phone_idx) == 0 and valid_phones(best_by_content) > 0:
            phone_idx = best_by_content
    else:
        phone_idx = best_by_content

    name_idx: int | None = None
    if has_header:
        lowered = [cell.strip().lower() for cell in header]
        name_idx = next((i for i, cell in enumerate(lowered) if cell.startswith("nome")), None)
        if name_idx is None:
            name_idx = next(
                (i for i, cell in enumerate(lowered) if "nome" in cell and "sobrenome" not in cell),
                None,
            )
        if name_idx == phone_idx:
            name_idx = None

    return SpreadsheetAnalysis(
        file_format=stream.file_format,
        detail=stream.detail,
        has_header=has_header,
        header=header,
        phone_idx=phone_idx,
        name_idx=name_idx,
        ncols=ncols,
        sample=data_sample,
        exhausted=len(raw_sample) <= SAMPLE_ROWS,
        stream=stream,
    )


def detect_currency_column(analysis: SpreadsheetAnalysis) -> int | None:
    """Suggest the most likely BRL currency column from header hints and sampled values."""
    candidates: list[tuple[int, bool, int]] = []
    for idx in range(analysis.ncols):
        header_name = analysis.header[idx].strip().lower() if idx < len(analysis.header) else ""
        header_hint = any(keyword in header_name for keyword in _CURRENCY_HEADER_KEYWORDS)
        evidence_count = sum(
            1
            for row in analysis.sample[:SAMPLE_ROWS]
            if idx < len(row)
            and (parsed := parse_currency_value(row[idx])) is not None
            and parsed[1]
        )
        if header_hint or evidence_count:
            candidates.append((idx, header_hint, evidence_count))

    if not candidates:
        return None
    return max(candidates, key=lambda item: (item[1], item[2], -item[0]))[0]


def build_preview(source: str | bytes | bytearray | BinaryIO, preview_rows: int = 8) -> dict:
    """Return a structured preview describing how the file will be interpreted."""
    analysis = analyze_spreadsheet(source)
    if analysis is None:
        return {"empty": True}

    try:
        currency_idx = detect_currency_column(analysis)
        if analysis.exhausted:
            total_rows: int | None = len(analysis.sample)
            approximate = False
        else:
            estimated = analysis.stream.estimate_total()
            if estimated is None:
                total_rows = None
            else:
                header_offset = 1 if analysis.has_header else 0
                total_rows = max(estimated - header_offset, len(analysis.sample))
            approximate = True
    finally:
        analysis.close()

    ncols = max(analysis.ncols, len(analysis.header))
    columns = [
        *analysis.header,
        *[f"Coluna {i + 1}" for i in range(len(analysis.header), ncols)],
    ]
    rows = [[*row, *[""] * (ncols - len(row))] for row in analysis.sample[:preview_rows]]
    return {
        "empty": False,
        "file_format": analysis.file_format,
        "delimiter": analysis.detail if analysis.file_format == "csv" else "",
        "sheet_name": analysis.detail if analysis.file_format == "xlsx" else "",
        "has_header": analysis.has_header,
        "columns": columns,
        "rows": rows,
        "phone_column": analysis.phone_idx,
        "name_column": analysis.name_idx,
        "currency_column": currency_idx,
        "total_rows": total_rows,
        "approximate": approximate,
    }


def process_contacts_stream(
    source: str | bytes | bytearray | BinaryIO,
    *,
    max_rows: int | None = None,
    phone_column: int | None = None,
) -> ProcessingSummary:
    """Stream CSV/XLSX rows, normalize Brazilian numbers, and deduplicate in order."""
    summary = ProcessingSummary()
    analysis = analyze_spreadsheet(source)
    if analysis is None:
        return summary

    try:
        if phone_column is not None:
            if not (0 <= phone_column < analysis.ncols):
                raise InvalidColumnError(
                    "A coluna de telefone selecionada não existe nesta planilha."
                )
            selected_phone_idx = phone_column
            selected_name_idx = None if analysis.name_idx == phone_column else analysis.name_idx
        else:
            selected_phone_idx = analysis.phone_idx
            selected_name_idx = analysis.name_idx

        valid_map = summary.valid
        for row in analysis.iter_rows():
            summary.total += 1
            if max_rows is not None and summary.total > max_rows:
                raise RowLimitExceededError(
                    f"O arquivo passa do limite de {max_rows} linhas."
                )

            raw_phone = row[selected_phone_idx] if selected_phone_idx < len(row) else ""
            name = (
                row[selected_name_idx].strip()
                if selected_name_idx is not None and selected_name_idx < len(row)
                else ""
            )

            result = normalize_br_phone(raw_phone)
            if result.status == "ok" and result.number is not None:
                existing_name = valid_map.get(result.number)
                if existing_name is None:
                    valid_map[result.number] = name
                else:
                    summary.duplicates += 1
                    if not existing_name and name:
                        valid_map[result.number] = name
            elif result.status == "fixo":
                summary.landlines.append(DiscardedRow(name, raw_phone, result.reason))
            else:
                summary.invalid.append(DiscardedRow(name, raw_phone, result.reason))
    finally:
        analysis.close()

    return summary
