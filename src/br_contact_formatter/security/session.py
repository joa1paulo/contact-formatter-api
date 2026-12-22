"""HMAC-SHA256 stateless admin session cookie creation and verification."""

import base64
import hashlib
import hmac
import re
import secrets
import time
from typing import NamedTuple

from starlette.requests import Request

from br_contact_formatter.config.settings import Settings

SESSION_COOKIE_NAME = "sessao_admin"
SESSION_TTL_SECONDS = 12 * 60 * 60
MIN_ADMIN_PASSWORD_LEN = 16
MIN_SESSION_SECRET_LEN = 32
_COOKIE_PATTERN = re.compile(r"[A-Za-z0-9_-]+\.[0-9a-f]{64}")


class AuthConfigurationError(RuntimeError):
    """Raised when ADMIN_PASSWORD or SESSION_SECRET_KEY are missing or too short."""


class AdminCredentials(NamedTuple):
    """Validated administrative credentials and HMAC signing key."""

    username: str
    password: str
    secret_key: str


def get_admin_credentials(settings: Settings) -> AdminCredentials:
    """Validate and return configured admin credentials."""
    if (
        len(settings.admin_password) < MIN_ADMIN_PASSWORD_LEN
        or len(settings.session_secret_key) < MIN_SESSION_SECRET_LEN
    ):
        raise AuthConfigurationError(
            "Configure ADMIN_PASSWORD (com pelo menos 16 caracteres) e "
            "SESSION_SECRET_KEY (com pelo menos 32 caracteres)."
        )
    return AdminCredentials(
        username=settings.admin_username,
        password=settings.admin_password,
        secret_key=settings.session_secret_key,
    )


def verify_credentials(username: str, password: str, credentials: AdminCredentials) -> bool:
    """Compare username and password in constant time."""
    user_ok = hmac.compare_digest(username, credentials.username)
    pass_ok = hmac.compare_digest(password, credentials.password)
    return user_ok and pass_ok


def create_session_cookie(username: str, secret_key: str, *, now: int | None = None) -> str:
    """Generate a signed stateless session cookie value."""
    issued_at = int(time.time()) if now is None else now
    expires_at = issued_at + SESSION_TTL_SECONDS
    nonce = secrets.token_urlsafe(18)
    payload = f"{username}\n{issued_at}\n{expires_at}\n{nonce}"
    encoded = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")
    signature = hmac.new(
        secret_key.encode("utf-8"),
        encoded.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{encoded}.{signature}"


def is_valid_session_cookie(
    cookie: str | None,
    settings: Settings,
    *,
    now: int | None = None,
) -> bool:
    """Verify cookie syntax, HMAC signature, expiration, and admin username."""
    if not cookie or len(cookie) > 1024 or not _COOKIE_PATTERN.fullmatch(cookie):
        return False
    try:
        credentials = get_admin_credentials(settings)
        encoded, signature = cookie.split(".", 1)
        expected = hmac.new(
            credentials.secret_key.encode("utf-8"),
            encoded.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return False

        padding = "=" * (-len(encoded) % 4)
        payload = base64.urlsafe_b64decode(encoded + padding).decode("utf-8")
        username, issued_str, expires_str, nonce = payload.split("\n", 3)
        current_time = int(time.time()) if now is None else now
        issued_at = int(issued_str)
        expires_at = int(expires_str)
        return (
            hmac.compare_digest(username, credentials.username)
            and bool(nonce)
            and issued_at <= current_time + 60
            and expires_at > current_time
            and (expires_at - issued_at) == SESSION_TTL_SECONDS
        )
    except (AuthConfigurationError, ValueError, UnicodeDecodeError):
        return False


def is_https_request(request: Request) -> bool:
    """Detect HTTPS either directly or behind a TLS-terminating reverse proxy."""
    if request.url.scheme == "https":
        return True
    forwarded_proto = request.headers.get("x-forwarded-proto", "")
    first_proto = forwarded_proto.split(",")[0].strip().lower()
    return first_proto == "https"
