"""REST endpoints for Cloudflare R2 tagged list storage, preview, and consolidated download."""

import os
import tempfile

from fastapi import APIRouter, BackgroundTasks, File, Form, Request, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from br_contact_formatter.api.routes_files import check_upload_size
from br_contact_formatter.api.schemas import (
    R2SaveResponse,
    TagListResponse,
    TagPreviewResponse,
)

router = APIRouter(prefix="/api/r2", tags=["storage"])


@router.get("/tags", response_model=TagListResponse)
def list_tags(request: Request) -> TagListResponse:
    """List saved tag slugs from R2 without downloading Parquet batches."""
    r2_service = request.app.state.r2_service
    return TagListResponse(tags=r2_service.list_tags())


@router.post("/save", response_model=R2SaveResponse)
def save_to_r2(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    tag: str = Form(...),
    file_type: str = Form(...),
    has_header: bool = Form(True),
) -> R2SaveResponse:
    """Save a processed CSV or ZIP result as a ZSTD Parquet batch under a tag."""
    settings = request.app.state.settings
    r2_service = request.app.state.r2_service
    check_upload_size(file, settings)

    result = r2_service.save_result(
        file.file,
        tag,
        file_type,
        has_header=has_header,
    )
    scheduled = bool(result["compaction_needed"])
    if scheduled:
        background_tasks.add_task(r2_service.compact_in_background, result["tag"])

    return R2SaveResponse(
        tag=result["tag"],
        object_key=result["object_key"],
        compaction_scheduled=scheduled,
    )


@router.get("/tags/{slug}/preview", response_model=TagPreviewResponse)
def preview_tag(request: Request, slug: str) -> TagPreviewResponse:
    """Return up to 20 deduplicated rows for the requested tag."""
    r2_service = request.app.state.r2_service
    data = r2_service.preview_tag(slug, limit=20)
    return TagPreviewResponse(**data)


@router.get("/tags/{slug}/download")
def download_tag(request: Request, slug: str) -> FileResponse:
    """Export all deduplicated rows for a tag as a UTF-8 CSV and remove the temp file afterward."""
    r2_service = request.app.state.r2_service
    with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as temp_file:
        temp_path = temp_file.name

    ready = False
    try:
        r2_service.export_tag_csv(slug, temp_path)
        ready = True
    finally:
        if not ready and os.path.exists(temp_path):
            os.unlink(temp_path)

    return FileResponse(
        path=temp_path,
        media_type="text/csv; charset=utf-8",
        filename=f"{slug}.csv",
        background=BackgroundTask(os.unlink, temp_path),
    )
