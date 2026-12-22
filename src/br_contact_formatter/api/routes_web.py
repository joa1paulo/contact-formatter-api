"""Web UI routes serving Jinja2 templates."""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["web"])


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request) -> HTMLResponse:
    """Render the main conversational dashboard."""
    settings = request.app.state.settings
    templates = request.app.state.templates
    max_rows_br = f"{settings.max_rows:,}".replace(",", ".")
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "max_upload_mb": settings.max_upload_mb,
            "max_rows_br": max_rows_br,
        },
    )
