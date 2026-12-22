"""Contact processing and cross-referencing service."""

import gc
import tempfile

from br_contact_formatter.domain.merger import merge_summaries
from br_contact_formatter.domain.models import ProcessingSummary
from br_contact_formatter.exceptions.domain_errors import BadRequestError, RowLimitExceededError
from br_contact_formatter.io.analyzer import process_contacts_stream
from br_contact_formatter.io.exporter import write_contacts_zip


def process_contacts(
    primary_source,
    *,
    contacted_source=None,
    contacted_summary: ProcessingSummary | None = None,
    contacted_tag: str | None = None,
    export_format: str = "csv",
    max_rows: int | None = None,
    spool_ram_bytes: int = 8 * 1024 * 1024,
    phone_column: int | None = None,
) -> tuple[tempfile.SpooledTemporaryFile[bytes], dict]:
    """Process contacts, optionally cross-reference against a file or saved tag, and build a ZIP."""
    if contacted_source is not None and contacted_summary is not None:
        raise BadRequestError(
            "Escolha apenas uma referência de já contatados: planilha enviada ou lista salva."
        )

    has_contacted = contacted_source is not None or contacted_summary is not None
    remaining_rows = max_rows

    try:
        if contacted_summary is not None:
            resolved_contacted = contacted_summary
            if remaining_rows is not None:
                remaining_rows = max(remaining_rows - resolved_contacted.total, 0)
        elif contacted_source is not None:
            resolved_contacted = process_contacts_stream(contacted_source, max_rows=remaining_rows)
            if remaining_rows is not None:
                remaining_rows -= resolved_contacted.total
        else:
            resolved_contacted = ProcessingSummary()

        primary_summary = process_contacts_stream(
            primary_source,
            max_rows=remaining_rows,
            phone_column=phone_column,
        )
    except RowLimitExceededError:
        limit_br = f"{max_rows:,}".replace(",", ".") if max_rows is not None else ""
        raise RowLimitExceededError(
            f"Os arquivos passam do limite de {limit_br} linhas por processamento "
            "(somando as duas listas). Divida em partes menores."
        ) from None

    merge_result = merge_summaries(resolved_contacted, primary_summary)

    zip_file = tempfile.SpooledTemporaryFile(max_size=spool_ram_bytes)
    try:
        write_contacts_zip(merge_result, export_format, has_contacted, zip_file)
    except BaseException:
        zip_file.close()
        raise
    zip_file.seek(0)

    statistics = {
        "primary": {
            "total": primary_summary.total,
            "new": merge_result.new_count,
            "already_contacted_removed": merge_result.already_contacted_count,
            "landlines": len(primary_summary.landlines),
            "invalid": len(primary_summary.invalid),
            "duplicates": primary_summary.duplicates,
            "merged": merge_result.merged_count if has_contacted else None,
        },
        "contacted": (
            {
                "total": resolved_contacted.total,
                "valid": len(resolved_contacted.valid),
                "landlines": len(resolved_contacted.landlines),
                "invalid": len(resolved_contacted.invalid),
                "duplicates": resolved_contacted.duplicates,
                "source_tag": contacted_tag,
            }
            if has_contacted
            else None
        ),
    }

    del merge_result, primary_summary, resolved_contacted
    gc.collect()
    return zip_file, statistics
