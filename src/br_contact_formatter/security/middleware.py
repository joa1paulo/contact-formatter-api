"""Authentication enforcement middleware for pages and API routes."""

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from br_contact_formatter.exceptions.handlers import build_error_response
from br_contact_formatter.security.session import SESSION_COOKIE_NAME, is_valid_session_cookie

_PUBLIC_PATHS = {"/health", "/login", "/logout"}


class AuthMiddleware(BaseHTTPMiddleware):
    """Require a valid admin session cookie for all non-public routes."""

    async def dispatch(self, request: Request, call_next) -> Response:
        path = request.url.path
        if path in _PUBLIC_PATHS or path.startswith("/static/"):
            return await call_next(request)

        settings = request.app.state.settings
        cookie = request.cookies.get(SESSION_COOKIE_NAME)
        if not is_valid_session_cookie(cookie, settings):
            if path.startswith("/api/"):
                return build_error_response(
                    status_code=401,
                    message="Faça login para continuar.",
                    path=path,
                )
            return RedirectResponse("/login", status_code=303)

        return await call_next(request)
