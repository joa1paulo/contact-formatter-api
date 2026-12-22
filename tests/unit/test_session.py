"""Unit tests for HMAC session cookie generation and verification."""

import pytest

from br_contact_formatter.config.settings import Settings
from br_contact_formatter.security.session import (
    SESSION_TTL_SECONDS,
    AuthConfigurationError,
    create_session_cookie,
    get_admin_credentials,
    is_valid_session_cookie,
    verify_credentials,
)


def test_valid_session_cookie_passes_verification(test_settings: Settings) -> None:
    cookie = create_session_cookie("admin", test_settings.session_secret_key, now=1_700_000_000)

    assert is_valid_session_cookie(cookie, test_settings, now=1_700_000_010) is True


def test_expired_session_cookie_is_rejected(test_settings: Settings) -> None:
    now = 1_700_000_000
    cookie = create_session_cookie("admin", test_settings.session_secret_key, now=now)

    assert is_valid_session_cookie(cookie, test_settings, now=now + SESSION_TTL_SECONDS) is False


def test_tampered_session_cookie_is_rejected(test_settings: Settings) -> None:
    cookie = create_session_cookie("admin", test_settings.session_secret_key, now=1_700_000_000)
    encoded, signature = cookie.split(".", 1)
    flipped = ("0" if signature[0] != "0" else "1") + signature[1:]

    assert is_valid_session_cookie(f"{encoded}.{flipped}", test_settings, now=1_700_000_010) is False


def test_cookie_for_different_username_is_rejected(test_settings: Settings) -> None:
    cookie = create_session_cookie("other", test_settings.session_secret_key, now=1_700_000_000)

    assert is_valid_session_cookie(cookie, test_settings, now=1_700_000_010) is False


def test_short_password_or_secret_raises_configuration_error() -> None:
    weak = Settings(_env_file=None, ADMIN_PASSWORD="short", SESSION_SECRET_KEY="x" * 32)
    with pytest.raises(AuthConfigurationError):
        get_admin_credentials(weak)

    weak_secret = Settings(_env_file=None, ADMIN_PASSWORD="a" * 16, SESSION_SECRET_KEY="short")
    with pytest.raises(AuthConfigurationError):
        get_admin_credentials(weak_secret)


def test_verify_credentials_checks_both_fields(test_settings: Settings) -> None:
    creds = get_admin_credentials(test_settings)
    assert verify_credentials("admin", test_settings.admin_password, creds) is True
    assert verify_credentials("admin", "wrong-password", creds) is False
    assert verify_credentials("other", test_settings.admin_password, creds) is False
