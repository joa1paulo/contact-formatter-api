"""Pydantic response schemas for HTTP endpoints."""

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Health check payload returned by GET /health."""

    status: str = "UP"


class ErrorResponse(BaseModel):
    """Standardized error payload returned across all API error handlers."""

    timestamp: str
    status: int
    error: str
    message: str
    path: str
    field_errors: dict[str, str] = Field(default_factory=dict)


class PreviewResponse(BaseModel):
    """Structured preview returned by POST /api/preview."""

    empty: bool
    file_format: str = ""
    delimiter: str = ""
    sheet_name: str = ""
    has_header: bool = False
    columns: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    phone_column: int = 0
    name_column: int | None = None
    currency_column: int | None = None
    total_rows: int | None = None
    approximate: bool = False


class TagListResponse(BaseModel):
    """List of normalized tag slugs available in cloud storage."""

    tags: list[str]


class R2SaveResponse(BaseModel):
    """Confirmation payload returned after saving a result batch to R2."""

    tag: str
    object_key: str
    compaction_scheduled: bool


class TagPreviewResponse(BaseModel):
    """Deduplicated sample of rows stored under a tag."""

    tag: str
    columns: list[str]
    rows: list[list[str | None]]
    key_column: str
