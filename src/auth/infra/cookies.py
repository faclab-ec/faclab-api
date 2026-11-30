from datetime import datetime

from fastapi import Request, Response

from config import config

# With AUTH_COOKIE_SECURE the browser only takes it over HTTPS and nobody can
# set it over HTTP or from a subdomain without Secure (S9.4, ASVS 3.3.1).
# Without it (local, the LAN over plain HTTP) the prefix would make browsers
# drop the cookie, so it keeps the old name
SECURE_REFRESH_COOKIE = "__Secure-faclab_refresh"
# The name before S9.4: still read so the sessions open at the deploy keep
# working (they end at their maximum age, 12 hours at most)
LEGACY_REFRESH_COOKIE = "faclab_refresh"
# Only the auth endpoints ever receive the refresh token
REFRESH_COOKIE_PATH = "/api/auth"


def refresh_cookie_name() -> str:
    if config.AUTH_COOKIE_SECURE:
        return SECURE_REFRESH_COOKIE
    return LEGACY_REFRESH_COOKIE


def read_refresh_cookie(request: Request) -> str | None:
    """The refresh token of the request, under its name or the old one"""
    return request.cookies.get(refresh_cookie_name()) or request.cookies.get(
        LEGACY_REFRESH_COOKIE
    )


def set_refresh_cookie(
    response: Response, refresh_token: str, expires_at: datetime
) -> None:
    """HttpOnly so scripts can't read it; SameSite=Strict so other sites can't
    make the browser send it. It lasts as long as its session may (never past
    its maximum age)."""
    name = refresh_cookie_name()
    max_age = round((expires_at - datetime.now()).total_seconds())
    response.set_cookie(
        name,
        refresh_token,
        max_age=max(0, min(max_age, config.JWT_REFRESH_TTL_SECONDS)),
        path=REFRESH_COOKIE_PATH,
        domain=config.AUTH_COOKIE_DOMAIN,
        secure=config.AUTH_COOKIE_SECURE,
        httponly=True,
        samesite="strict",
    )
    if name != LEGACY_REFRESH_COOKIE:
        _delete(response, LEGACY_REFRESH_COOKIE)


def clear_refresh_cookie(response: Response) -> None:
    _delete(response, refresh_cookie_name())
    if refresh_cookie_name() != LEGACY_REFRESH_COOKIE:
        _delete(response, LEGACY_REFRESH_COOKIE)


def _delete(response: Response, name: str) -> None:
    response.delete_cookie(
        name,
        path=REFRESH_COOKIE_PATH,
        domain=config.AUTH_COOKIE_DOMAIN,
        secure=config.AUTH_COOKIE_SECURE,
        httponly=True,
        samesite="strict",
    )
