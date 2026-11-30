"""The user's own sessions (S9.4, ASVS 7.5.2): see them and close them.

Closing asks for the password again, so a stolen access token can't throw the
real user out of every device."""

from dataclasses import dataclass
from datetime import UTC, datetime

from wireup import injectable

from src.auth.app.repositories import AuthSessionRepository, UserRepository
from src.auth.app.services.password_hasher import PasswordHasher
from src.auth.domain.entities import SessionPolicy
from src.auth.domain.exceptions import InvalidCredentialsError
from src.shared.app.commands import Command, CommandHandler
from src.shared.app.queries import Query, QueryHandler
from src.shared.domain.exceptions import NotFoundError
from src.tenancy.app.repositories import TenantRepository


@dataclass
class ListMySessionsQuery(Query):
    user_id: int = 0
    # The session of the request, marked `current`
    current_session_id: int | None = None


@injectable(lifetime="scoped")
class ListMySessionsQueryHandler(QueryHandler[ListMySessionsQuery, list[dict]]):
    """Las sesiones activas del usuario en todas sus empresas, la más nueva
    primero, con hasta cuándo valen (su vida máxima incluida)"""

    def __init__(
        self,
        sessions: AuthSessionRepository,
        tenants: TenantRepository,
        policy: SessionPolicy,
    ):
        self.sessions = sessions
        self.tenants = tenants
        self.policy = policy

    def _handle(self, query: ListMySessionsQuery) -> list[dict]:
        now = datetime.now()
        sessions = [
            session
            for session in self.sessions.active_for_user(query.user_id, now)
            if self.policy.is_active(session, now)
        ]
        names = {
            tenant.id: tenant.trade_name or tenant.legal_name
            for tenant in self.tenants.get_many({s.tenant_id for s in sessions})
        }
        return [
            {
                "id": session.require_id(),
                "tenant_id": session.tenant_id,
                "tenant_name": names.get(session.tenant_id),
                "created_at": _aware(session.created_at),
                "last_used_at": _aware(session.refreshed_at or session.created_at),
                "expires_at": _aware(_ends_at(session, self.policy)),
                "user_agent": session.user_agent,
                "ip_address": session.ip_address,
                "current": session.id == query.current_session_id,
            }
            for session in sessions
        ]


@dataclass
class RevokeMySessionsCommand(Command):
    user_id: int = 0
    password: str = ""
    # The session to close; None closes every one but the current
    session_id: int | None = None
    current_session_id: int | None = None


@dataclass(frozen=True)
class RevokedSessions:
    revoked: int
    # The request's own session was closed: its refresh cookie goes too
    current: bool


@injectable(lifetime="scoped")
class RevokeMySessionsCommandHandler(
    CommandHandler[RevokeMySessionsCommand, RevokedSessions]
):
    """Cierra una sesión del usuario, o todas menos la actual, después de
    comprobar su contraseña. Una sesión de otro usuario no existe para él."""

    def __init__(
        self,
        users: UserRepository,
        sessions: AuthSessionRepository,
        hasher: PasswordHasher,
    ):
        self.users = users
        self.sessions = sessions
        self.hasher = hasher

    def _handle(self, command: RevokeMySessionsCommand) -> RevokedSessions:
        user = self.users.get_by_id(command.user_id)
        if user is None or not self.hasher.verify(command.password, user.password_hash):
            raise InvalidCredentialsError("current password is incorrect")

        now = datetime.now()
        if command.session_id is None:
            revoked = self.sessions.revoke_all_for_user(
                command.user_id, now, keep_session_id=command.current_session_id
            )
            return RevokedSessions(revoked=revoked, current=False)

        session = self.sessions.first_for_update(id=command.session_id)
        if session is None or session.user_id != command.user_id:
            raise NotFoundError(f"Session with id {command.session_id} not found")
        revoked = 1 if session.revoked_at is None else 0
        session.revoke(now)
        self.sessions.update(session)
        return RevokedSessions(
            revoked=revoked, current=session.id == command.current_session_id
        )


def _aware(value: datetime | None) -> datetime | None:
    """Sessions keep the server's local time without a zone: answered in UTC,
    so the browser shows them in its own"""
    return value.astimezone(UTC) if value is not None else None


def _ends_at(session, policy: SessionPolicy) -> datetime:
    if session.created_at is None:
        return session.expires_at
    return min(session.expires_at, session.created_at + policy.max_age)
