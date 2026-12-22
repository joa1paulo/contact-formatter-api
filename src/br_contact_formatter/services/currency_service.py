"""BRL currency column formatting service."""

import tempfile

from br_contact_formatter.io.exporter import format_currency_stream


def process_currency(
    source,
    *,
    column_index: int,
    max_rows: int | None = None,
    spool_ram_bytes: int = 8 * 1024 * 1024,
) -> tuple[tempfile.SpooledTemporaryFile[bytes], dict[str, int]]:
    """Format a selected currency column in streaming mode while respecting row limits."""
    return format_currency_stream(
        source,
        column_index=column_index,
        max_rows=max_rows,
        spool_ram_bytes=spool_ram_bytes,
    )
