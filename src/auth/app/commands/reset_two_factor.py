from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from wireup import injectable

from src.auth.app.commands.members import get_user, lock_membership, member_dict
from src.auth.app.repositories import (
    AuthSessionRepository,
    TwoFactorRepository,
    UserRepository,
)
from src.auth.domain.exceptions import (
    OwnTwoFactorResetError,
    TwoFactorNotEnabledError,
    UserInOtherTenantsError,
)
from src.shared.app.audit import AuditAction, AuditTrail
from src.shared.app.commands import Command, CommandHandler
from src.shared.app.platform import PlatformOperators, UserIsPlatformOperatorError
from src.tenancy.app.repositories import MembershipRepository


@dataclass
class ResetTwoFactorCommand(Command):
    tenant_id: UUID
    user_id: int = 0
    reset_by_user_id: int = 0


@injectable(lifetime="scoped")
class ResetTwoFactorCommandHandler(CommandHandler[ResetTwoFactorCommand, dict]):
    """Quita el segundo factor de un usuario de la empresa que perdió el
    teléfono y sus códigos de recuperación (S9.5): su próximo login le pide
    activarlo de nuevo. Cierra todas sus sesiones y queda en la bitácora.

    El administrador comprueba antes quién lo pide (docs/segundo-factor-guia.md).
    Como la contraseña, el segundo factor sirve en todas las empresas del
    usuario: si también trabaja en otra, o es operador de la plataforma, el
    administrador de esta no puede quitarlo (la CLI de la plataforma sí). Nadie
    se lo quita a sí mismo por aquí: lo apaga desde su cuenta, con un código.
    """

    def __init__(
        self,
        repo: UserRepository,
        two_factors: TwoFactorRepository,
        session_repo: AuthSessionRepository,
        memberships: MembershipRepository,
        audit: AuditTrail,
        operators: PlatformOperators,
    ):
        self.repo = repo
        self.two_factors = two_factors
        self.session_repo = session_repo
        self.memberships = memberships
        self.audit = audit
        self.operators = operators

    def _handle(self, command: ResetTwoFactorCommand) -> dict:
        membership = lock_membership(
            self.memberships, command.tenant_id, command.user_id
        )
        if command.user_id == command.reset_by_user_id:
            raise OwnTwoFactorResetError()
        if self.memberships.has_active_elsewhere(command.user_id, command.tenant_id):
            raise UserInOtherTenantsError(
                command.user_id,
                "the user also belongs to another tenant; their second factor "
                "is reset by the platform's support",
            )
        if self.operators.is_operator(command.user_id):
            raise UserIsPlatformOperatorError(
                command.user_id,
                "the user is a platform operator; their second factor is reset "
                "with the platform's CLI",
            )
        user = get_user(self.repo, command.user_id)
        if not self.two_factors.delete_for_user(user.require_id()):
            raise TwoFactorNotEnabledError()

        # Whoever had the phone or the codes is logged out
        self.session_repo.revoke_all_for_user(user.require_id(), datetime.now())
        self.audit.record(AuditAction.USER_TWO_FACTOR_RESET, user.require_id())
        return member_dict(user, membership, self.repo)
