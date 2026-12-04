from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from wireup import injectable

from src.auth.app.commands.last_admin import ensure_not_last_admin
from src.auth.app.commands.members import get_user, lock_membership, member_dict
from src.auth.app.repositories import AuthSessionRepository, UserRepository
from src.auth.domain.entities import Role
from src.shared.app.audit import AuditAction, AuditTrail
from src.shared.app.commands import Command, CommandHandler
from src.tenancy.app.repositories import MembershipRepository


@dataclass
class UpdateUserRoleCommand(Command):
    tenant_id: UUID
    user_id: int = 0
    role: int = Role.VIEWER.value


@injectable(lifetime="scoped")
class UpdateUserRoleCommandHandler(CommandHandler[UpdateUserRoleCommand, dict]):
    """Cambia el rol del usuario en la empresa (su membresía). Sus sesiones
    en la empresa se cierran (S9.4): sus tokens llevan el rol anterior, así
    que vuelve a iniciar sesión con el nuevo."""

    def __init__(
        self,
        repo: UserRepository,
        session_repo: AuthSessionRepository,
        memberships: MembershipRepository,
        audit: AuditTrail,
    ):
        self.repo = repo
        self.session_repo = session_repo
        self.memberships = memberships
        self.audit = audit

    def _handle(self, command: UpdateUserRoleCommand) -> dict:
        membership = lock_membership(
            self.memberships, command.tenant_id, command.user_id
        )
        user = get_user(self.repo, command.user_id)

        role = Role(command.role)
        if role != Role.ADMIN:
            ensure_not_last_admin(user, membership, self.memberships)
        before = {"role": membership.role.name}
        changed = membership.role != role
        membership.change_role(role)
        membership = self.memberships.update(membership)
        if changed:
            self.session_repo.revoke_all_for_user(
                user.require_id(), datetime.now(), tenant_id=command.tenant_id
            )
        self.audit.record(
            AuditAction.USER_ROLE_CHANGED,
            command.user_id,
            before=before,
            after={"role": membership.role.name},
        )
        return member_dict(user, membership, self.repo)
