"""FastAPI application factory."""

import threading
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from br_contact_formatter import __version__
from br_contact_formatter.api.routes_auth import router as auth_router
from br_contact_formatter.api.routes_files import router as files_router
from br_contact_formatter.api.routes_health import router as health_router
from br_contact_formatter.api.routes_r2 import router as r2_router
from br_contact_formatter.api.routes_web import router as web_router
from br_contact_formatter.config.logging import RequestLoggingMiddleware, configure_logging
from br_contact_formatter.config.settings import Settings, get_settings
from br_contact_formatter.exceptions.handlers import register_exception_handlers
from br_contact_formatter.security.middleware import AuthMiddleware
from br_contact_formatter.services.r2_service import R2Service
from br_contact_formatter.storage.r2_repository import R2Repository

_WEB_DIR = Path(__file__).resolve().parent / "web"


def create_app(
    settings: Settings | None = None,
    *,
    r2_repository: R2Repository | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.log_level)

    application = FastAPI(
        title="Formatador de Contatos",
        version=__version__,
    )
    job_lock = threading.Semaphore(1)
    repo = r2_repository or R2Repository(resolved_settings)

    application.state.settings = resolved_settings
    application.state.job_lock = job_lock
    application.state.r2_repository = repo
    application.state.r2_service = R2Service(repo, job_lock)
    application.state.templates = Jinja2Templates(directory=str(_WEB_DIR / "templates"))

    # Middleware runs LIFO: RequestLoggingMiddleware wraps AuthMiddleware
    application.add_middleware(AuthMiddleware)
    application.add_middleware(RequestLoggingMiddleware)
    register_exception_handlers(application)

    application.mount("/static", StaticFiles(directory=str(_WEB_DIR / "static")), name="static")

    application.include_router(health_router)
    application.include_router(auth_router)
    application.include_router(web_router)
    application.include_router(files_router)
    application.include_router(r2_router)
    return application


app = create_app()
