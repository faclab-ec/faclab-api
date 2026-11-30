from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from wireup import injectable

from src.auth.app.commands.members import lock_membership
from src.auth.app.repositories import AuthSessionRepository
from src.shared.app.audit import AuditAction, AuditTrail
from src.shared.app.commands import Command, CommandHandler
from src.tenancy.app.repositories import MembershipRepository


@dataclass
class RevokeUserSessionsCommand(Command):
    tenant_id: UUID
    user_id: int = 0


@injectable(lifetime="scoped")
class RevokeUserSessionsCommandHandler(CommandHandler[RevokeUserSessionsCommand, dict]):
    """Cierra todas las sesiones del usuario en la empresa (S9.4, ASVS
    7.4.5): un equipo perdido, una contraseña expuesta. Sus access tokens
    dejan de servir en segundos; sus otras empresas no cambian."""

    def __init__(
        self,
        session_repo: AuthSessionRepository,
        memberships: MembershipRepository,
        audit: AuditTrail,
    ):
        self.session_repo = session_repo
        self.memberships = memberships
        self.audit = audit

    def _handle(self, command: RevokeUserSessionsCommand) -> dict:
        lock_membership(self.memberships, command.tenant_id, command.user_id)
        revoked = self.session_repo.revoke_all_for_user(
            command.user_id, datetime.now(), tenant_id=command.tenant_id
        )
        self.audit.record(
            AuditAction.USER_SESSIONS_REVOKED,
            command.user_id,
            after={"sessions": revoked},
        )
        return {"user_id": command.user_id, "revoked": revoked}
