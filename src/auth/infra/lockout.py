from datetime import timedelta

from wireup import injectable

from config import config
from src.auth.domain.entities import LoginLockoutPolicy, SessionPolicy


@injectable(lifetime="singleton")
def login_lockout_policy() -> LoginLockoutPolicy:
    return LoginLockoutPolicy(
        max_failures_per_user=config.LOGIN_MAX_FAILURES_PER_USER,
        max_failures_per_ip=config.LOGIN_MAX_FAILURES_PER_IP,
        window=timedelta(seconds=config.LOGIN_FAILURE_WINDOW_SECONDS),
        lockout=timedelta(seconds=config.LOGIN_LOCKOUT_SECONDS),
    )


@injectable(lifetime="singleton")
def session_policy() -> SessionPolicy:
    return SessionPolicy(
        refresh_ttl=timedelta(seconds=config.JWT_REFRESH_TTL_SECONDS),
        max_age=timedelta(seconds=config.AUTH_SESSION_MAX_AGE_SECONDS),
        max_per_user=config.AUTH_MAX_SESSIONS_PER_USER,
    )
