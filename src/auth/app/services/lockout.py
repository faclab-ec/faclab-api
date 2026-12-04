from datetime import datetime

from src.auth.app.repositories import LoginFailureRepository
from src.auth.domain.entities import LoginLockoutPolicy


def is_locked(
    failures: LoginFailureRepository,
    policy: LoginLockoutPolicy,
    now: datetime,
    *,
    username: str | None = None,
    ip_address: str | None = None,
) -> bool:
    """Whether that username (or client IP) is locked out by its recent failures:
    wrong passwords and, since S9.5, wrong second-factor codes"""
    last = failures.last_failure_at(username=username, ip_address=ip_address)
    if last is None or now >= last + policy.lockout:
        return False
    limit = (
        policy.max_failures_per_user
        if username is not None
        else policy.max_failures_per_ip
    )
    count = failures.count_since(
        last - policy.window, username=username, ip_address=ip_address
    )
    return count >= limit


def is_attempt_locked(
    failures: LoginFailureRepository,
    policy: LoginLockoutPolicy,
    now: datetime,
    username: str,
    ip_address: str | None,
) -> bool:
    """The username or the client IP is locked"""
    return is_locked(failures, policy, now, username=username) or (
        ip_address is not None
        and is_locked(failures, policy, now, ip_address=ip_address)
    )
