"""Authentication routes: login form, session creation, and logout."""

import html

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from br_contact_formatter.security.session import (
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    AuthConfigurationError,
    create_session_cookie,
    get_admin_credentials,
    is_https_request,
    verify_credentials,
)

router = APIRouter(tags=["auth"])


def _render_fallback_login(error_message: str = "") -> str:
    escaped_error = html.escape(error_message)
    return (
        "<!doctype html><html lang='pt-BR'><head><meta charset='utf-8'>"
        "<title>Entrar · Formatador de Contatos</title></head><body>"
        "<h1>Formatador de Contatos</h1>"
        "<form method='post' action='/login'>"
        "<input name='username' required><input type='password' name='password' required>"
        "<button type='submit'>Entrar</button>"
        f"<div role='alert'>{escaped_error}</div>"
        "</form></body></html>"
    )


def render_login_response(
    request: Request,
    *,
    error_message: str = "",
    status_code: int = 200,
) -> HTMLResponse:
    """Render login page using Jinja2 template if registered, else minimal HTML."""
    templates = getattr(request.app.state, "templates", None)
    if templates is not None:
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"error_message": error_message},
            status_code=status_code,
        )
    return HTMLResponse(_render_fallback_login(error_message), status_code=status_code)


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, erro: str | None = None) -> HTMLResponse:
    """Display the administrative login page."""
    error_message = "Usuário ou senha inválidos." if erro else ""
    return render_login_response(request, error_message=error_message)


@router.post("/login")
def login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
):
    """Validate admin credentials and issue an HttpOnly signed session cookie."""
    settings = request.app.state.settings
    try:
        credentials = get_admin_credentials(settings)
    except AuthConfigurationError as exc:
        return render_login_response(request, error_message=str(exc), status_code=503)

    if not verify_credentials(username, password, credentials):
        return RedirectResponse("/login?erro=1", status_code=303)

    response = RedirectResponse("/", status_code=303)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=create_session_cookie(credentials.username, credentials.secret_key),
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=is_https_request(request),
        samesite="strict",
        path="/",
    )
    return response


@router.post("/logout")
def logout() -> RedirectResponse:
    """Clear the session cookie and redirect to the login page."""
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/", samesite="strict")
    return response
