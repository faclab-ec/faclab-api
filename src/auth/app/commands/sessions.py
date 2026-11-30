import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

from src.auth.app.repositories import AuthSessionRepository
from src.auth.app.services.token_service import TokenPair, TokenService
from src.auth.domain.entities import AuthSession, SessionPolicy, User
from src.tenancy.app.repositories import MembershipRepository
from src.tenancy.domain.entities import Membership, Tenant

# What fits the columns of auth_sessions
_USER_AGENT_LENGTH = 255
_IP_LENGTH = 45


@dataclass(frozen=True)
class SessionDevice:
    """Desde dónde se abre una sesión: lo que el usuario ve en sus sesiones
    activas para reconocerlas (S9.4)"""

    user_agent: str | None = None
    ip_address: str | None = None


@dataclass(frozen=True)
class OpenedSession:
    """Los tokens de una sesión, la empresa a la que pertenece y hasta cuándo
    vale su refresh (la cookie no dura más)"""

    pair: TokenPair
    tenant: Tenant
    expires_at: datetime


def branch_limit(
    memberships: MembershipRepository, membership: Membership
) -> list[int] | None:
    """Las sucursales a las que la membresía está limitada (claim `bids`); sin
    filas en `user_branch_access`, None: puede entrar a todas"""
    return memberships.branch_ids(membership.require_id()) or None


def open_session(
    session_repo: AuthSessionRepository,
    token_service: TokenService,
    policy: SessionPolicy,
    user: User,
    membership: Membership,
    tenant: Tenant,
    now: datetime,
    *,
    branch_ids: Collection[int] | None = None,
    device: SessionDevice | None = None,
) -> OpenedSession:
    """Abre una sesión del usuario en la empresa de la membresía y emite sus
    tokens. Si el usuario ya tiene el máximo de sesiones activas en esa
    empresa, se cierran las más antiguas."""
    device = device or SessionDevice()
    refresh_jti = uuid.uuid4().hex
    session = session_repo.create(
        AuthSession(
            user_id=user.require_id(),
            tenant_id=membership.tenant_id,
            created_at=now,
            expires_at=policy.expiry(now, now),
            refresh_jti=refresh_jti,
            refreshed_at=now,
            user_agent=_clip(device.user_agent, _USER_AGENT_LENGTH),
            ip_address=_clip(device.ip_address, _IP_LENGTH),
        )
    )
    session_repo.revoke_beyond(
        user.require_id(), membership.tenant_id, keep=policy.max_per_user, now=now
    )
    pair = token_service.issue_pair(
        user, membership, session.require_id(), refresh_jti, branch_ids=branch_ids
    )
    return OpenedSession(pair=pair, tenant=tenant, expires_at=session.expires_at)


def _clip(value: str | None, length: int) -> str | None:
    value = (value or "").strip()
    return value[:length] or None
