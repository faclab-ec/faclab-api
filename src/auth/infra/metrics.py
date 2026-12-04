"""Login metrics (S7.1): `faclab.auth.login.attempts` by result. Brute force
shows as `invalid` and `locked`; never the username nor the address."""

from collections.abc import Generator
from contextlib import contextmanager

from src.auth.domain.exceptions import (
    InvalidTwoFactorCodeError,
    LoginFailedError,
    LoginLockedError,
    NoActiveTenantError,
)
from src.shared.infra.telemetry_instruments import login_attempts


class LoginAttempt:
    """The result the attempt counts when it ends without an error"""

    def __init__(self) -> None:
        self.result = "success"

    def challenged(self) -> None:
        """The password was right and the second factor comes next (S9.5)"""
        self.result = "challenged"


@contextmanager
def login_attempt() -> Generator[LoginAttempt]:
    """success, challenged (right password, the second factor comes next),
    invalid (wrong username, password or second-factor code), locked (refused
    while the lockout lasts) or no_tenant (right password, no active tenant).
    Any other error is not an answer to the credentials and is not counted"""
    attempt = LoginAttempt()
    try:
        yield attempt
    except LoginLockedError:
        login_attempts.add(1, {"result": "locked"})
        raise
    except (LoginFailedError, InvalidTwoFactorCodeError):
        login_attempts.add(1, {"result": "invalid"})
        raise
    except NoActiveTenantError:
        login_attempts.add(1, {"result": "no_tenant"})
        raise
    login_attempts.add(1, {"result": attempt.result})
