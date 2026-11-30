from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from wireup import injectable

from src.auth.app.commands.members import lock_membership
from src.auth.app.repositories import AuthSessionRepository
from src.shared.app.audit import AuditAction, AuditTrail
from src.shared.app.commands import Command, CommandHandler
from src.tenancy.app.repositories import MembershipRepository


@dataclass
class SetUserBranchesCommand(Command):
    tenant_id: UUID
    user_id: int = 0
    branch_ids: list[int] = field(default_factory=list)


@injectable(lifetime="scoped")
class SetUserBranchesCommandHandler(CommandHandler[SetUserBranchesCommand, dict]):
    """Limita al usuario a esas sucursales de la empresa; sin ninguna, puede
    entrar a todas. Sus sesiones en la empresa se cierran (S9.4): sus tokens
    llevan las sucursales anteriores (claim `bids`), así que vuelve a iniciar
    sesión, como con un cambio de rol. Una sucursal que no es de la empresa
    falla su FK compuesta: `REFERENCE_NOT_FOUND`."""

    def __init__(
        self,
        memberships: MembershipRepository,
        session_repo: AuthSessionRepository,
        audit: AuditTrail,
    ):
        self.memberships = memberships
        self.session_repo = session_repo
        self.audit = audit

    def _handle(self, command: SetUserBranchesCommand) -> dict:
        membership = lock_membership(
            self.memberships, command.tenant_id, command.user_id
        )
        before = self.memberships.branch_ids(membership.require_id())
        self.memberships.set_branches(membership, command.branch_ids)
        branch_ids = self.memberships.branch_ids(membership.require_id())
        if sorted(before) != sorted(branch_ids):
            self.session_repo.revoke_all_for_user(
                command.user_id, datetime.now(), tenant_id=command.tenant_id
            )
        self.audit.record(
            AuditAction.USER_BRANCHES_CHANGED,
            command.user_id,
            before={"branch_ids": before},
            after={"branch_ids": branch_ids},
        )
        return {"user_id": command.user_id, "branch_ids": branch_ids}
