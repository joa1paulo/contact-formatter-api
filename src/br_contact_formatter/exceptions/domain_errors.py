"""Application and domain exception hierarchy."""


class AppError(Exception):
    """Base application exception mapped cleanly to an HTTP ErrorResponse."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        field_errors: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.field_errors = field_errors or {}


class BadRequestError(AppError):
    """400 Bad Request domain error."""

    def __init__(self, message: str, *, field_errors: dict[str, str] | None = None) -> None:
        super().__init__(message, status_code=400, field_errors=field_errors)


class UnsupportedFileError(BadRequestError):
    """File format is not supported or file content is corrupted."""


class InvalidColumnError(BadRequestError):
    """Selected column index is invalid for the uploaded spreadsheet."""


class RowLimitExceededError(BadRequestError):
    """Uploaded spreadsheet exceeds the configured row limit."""


class UnauthorizedError(AppError):
    """401 Unauthorized error."""

    def __init__(self, message: str = "Faça login para continuar.") -> None:
        super().__init__(message, status_code=401)


class TagNotFoundError(AppError):
    """404 Not Found error when an R2 tag has no Parquet batches."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=404)


class IncompatibleKeyError(AppError):
    """409 Conflict error when an R2 tag uses an incompatible deduplication key."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=409)


class FileTooLargeError(AppError):
    """413 Content Too Large error when an uploaded file exceeds MAX_UPLOAD_MB."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=413)


class R2NotConfiguredError(AppError):
    """503 Service Unavailable error when Cloudflare R2 settings are incomplete."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=503)
