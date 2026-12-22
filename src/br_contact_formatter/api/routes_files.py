"""REST endpoints for spreadsheet preview and contact/currency processing."""

import json
from collections.abc import Iterator

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import StreamingResponse

from br_contact_formatter.api.schemas import PreviewResponse
from br_contact_formatter.config.settings import Settings
from br_contact_formatter.exceptions.domain_errors import BadRequestError, FileTooLargeError
from br_contact_formatter.io.analyzer import build_preview
from br_contact_formatter.services.currency_service import process_currency
from br_contact_formatter.services.phone_service import process_contacts

router = APIRouter(prefix="/api", tags=["files"])
_STREAM_CHUNK = 1 << 20  # 1 MB


def check_upload_size(upload: UploadFile, settings: Settings) -> int:
    """Inspect spooled upload size and reject files above MAX_UPLOAD_MB."""
    file_obj = upload.file
    size = file_obj.seek(0, 2)
    file_obj.seek(0)
    if size > settings.max_upload_bytes:
        size_mb = size / 1_048_576
        raise FileTooLargeError(
            f"O arquivo tem {size_mb:.0f} MB e o limite é de {settings.max_upload_mb} MB. "
            "Divida em arquivos menores."
        )
    return size


def _iter_and_close(file_obj) -> Iterator[bytes]:
    try:
        while chunk := file_obj.read(_STREAM_CHUNK):
            yield chunk
    finally:
        file_obj.close()


@router.post("/preview", response_model=PreviewResponse)
def preview_file(request: Request, file: UploadFile = File(...)) -> PreviewResponse:
    """Analyze the beginning of an uploaded CSV/XLSX and return column/row preview."""
    settings: Settings = request.app.state.settings
    check_upload_size(file, settings)
    return PreviewResponse(**build_preview(file.file))


@router.post("/process")
def process_file(
    request: Request,
    primary_file: UploadFile = File(...),
    contacted_file: UploadFile | None = File(None),
    contacted_tag: str | None = Form(None),
    export_format: str = Form("csv"),
    currency_column: int = Form(-1),
    phone_column: int | None = Form(None),
) -> StreamingResponse:
    """Process contacts (returning a ZIP) or format a BRL currency column (returning CSV)."""
    settings: Settings = request.app.state.settings
    job_lock = request.app.state.job_lock

    if export_format not in ("csv", "txt"):
        raise BadRequestError("Formato de exportação deve ser 'csv' ou 'txt'.")
    if currency_column < -1:
        raise BadRequestError("Selecione uma coluna válida ou o modo de telefones.")
    if phone_column is not None and phone_column < 0:
        raise BadRequestError("Selecione uma coluna de telefone válida.")

    check_upload_size(primary_file, settings)

    if currency_column >= 0:
        with job_lock:
            csv_file, stats = process_currency(
                primary_file.file,
                column_index=currency_column,
                max_rows=settings.max_rows,
                spool_ram_bytes=settings.spool_ram_bytes,
            )

        size = csv_file.seek(0, 2)
        csv_file.seek(0)
        return StreamingResponse(
            _iter_and_close(csv_file),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Length": str(size),
                "Content-Disposition": 'attachment; filename="valores_formatados.csv"',
                "X-Statistics": json.dumps(stats),
                "Cache-Control": "no-store",
            },
        )

    contacted_source = None
    if (
        contacted_file is not None
        and contacted_file.filename
        and check_upload_size(contacted_file, settings) > 0
    ):
        contacted_source = contacted_file.file

    cleaned_tag = contacted_tag.strip() if contacted_tag else None
    if contacted_source is not None and cleaned_tag:
        raise BadRequestError(
            "Escolha apenas uma referência de já contatados: planilha enviada ou lista salva."
        )

    with job_lock:
        contacted_summary = None
        if cleaned_tag:
            r2_service = request.app.state.r2_service
            contacted_summary = r2_service.load_tag_contacts_summary(
                cleaned_tag,
                max_rows=settings.max_rows,
            )

        zip_file, stats = process_contacts(
            primary_file.file,
            contacted_source=contacted_source,
            contacted_summary=contacted_summary,
            contacted_tag=cleaned_tag,
            export_format=export_format,
            max_rows=settings.max_rows,
            spool_ram_bytes=settings.spool_ram_bytes,
            phone_column=phone_column,
        )

    size = zip_file.seek(0, 2)
    zip_file.seek(0)
    return StreamingResponse(
        _iter_and_close(zip_file),
        media_type="application/zip",
        headers={
            "Content-Length": str(size),
            "Content-Disposition": 'attachment; filename="contatos_formatados.zip"',
            "X-Statistics": json.dumps(stats),
            "Cache-Control": "no-store",
        },
    )
