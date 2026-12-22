"""Public health check endpoint."""

from fastapi import APIRouter

from br_contact_formatter.api.schemas import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Return service liveness status without authentication."""
    return HealthResponse(status="UP")
