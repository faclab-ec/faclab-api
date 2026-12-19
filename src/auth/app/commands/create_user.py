from dataclasses import dataclass
from uuid import UUID

from wireup import injectable

from src.auth.app.commands.members import member_dict
from src.auth.app.repositories import UserRepository
from src.auth.app.services.password_hasher import PasswordHasher
from src.auth.app.services.password_policy import PasswordPolicy
from src.auth.domain.entities import Role, User
from src.auth.domain.events import UserCreated
from src.auth.domain.exceptions import (
    EmailAlreadyExistsError,
    UsernameAlreadyExistsError,
)
from src.shared.app.audit import AuditAction, AuditTrail
from src.shared.app.commands import Command, CommandHandler
from src.shared.app.events import EventPublisher
from src.shared.app.plans import PlanLimits, PlanResource
from src.shared.domain.tenant import current_tenant
from src.shared.domain.value_objects import Email
from src.tenancy.app.repositories import MembershipRepository
from src.tenancy.domain.entities import Membership


@dataclass
class CreateUserCommand(Command):
    tenant_id: UUID
    username: str = ""
    email: str = ""
    password: str = ""
    role: int = Role.VIEWER.value
    is_active: bool = True
    full_name: str | None = None


@injectable(lifetime="scoped")
class CreateUserCommandHandler(CommandHandler[CreateUserCommand, dict]):
    """Crea el usuario (identidad global) y su membresía en la empresa. El
    usuario y el email son únicos en toda la plataforma. Un usuario activo ocupa
    un cupo del plan (S8.4); el primer administrador de la provisión, fuera de
    toda empresa, no lo consulta."""

    def __init__(
        self,
        repo: UserRepository,
        memberships: MembershipRepository,
        hasher: PasswordHasher,
        event_publisher: EventPublisher,
        limits: PlanLimits,
        audit: AuditTrail,
        passwords: PasswordPolicy,
    ):
        self.repo = repo
        self.memberships = memberships
        self.hasher = hasher
        self.passwords = passwords
        self.event_publisher = event_publisher
        self.limits = limits
        self.audit = audit

    def _handle(self, command: CreateUserCommand) -> dict:
        Email(command.email)
        self.passwords.ensure(
            command.password,
            tenant_id=command.tenant_id,
            username=command.username,
            email=command.email,
            full_name=command.full_name,
        )
        if command.is_active:
            self.limits.ensure_room(PlanResource.USERS)

        if self.repo.get_by_username(command.username) is not None:
            raise UsernameAlreadyExistsError(
                f"username '{command.username}' already exists"
            )
        if self.repo.get_by_email(command.email) is not None:
            # Without the email: the message reaches the log (S8.7)
            raise EmailAlreadyExistsError("email already exists")

        user = User(
            username=command.username,
            email=command.email,
            password_hash=self.hasher.hash(command.password),
        )
        user.rename(command.full_name)
        user = self.repo.create(user)
        membership = self.memberships.create(
            Membership(
                tenant_id=command.tenant_id,
                user_id=user.require_id(),
                role=Role(command.role),
                active=command.is_active,
            )
        )

        # Provisioning creates a tenant's first admin outside any tenant: a
        # platform action, logged by its CLI
        if current_tenant() is not None:
            self.audit.record(
                AuditAction.USER_CREATED,
                user.require_id(),
                after={
                    "username": user.username,
                    "full_name": user.full_name,
                    "role": membership.role.name,
                    "active": membership.active,
                },
            )

        self.event_publisher.publish(
            UserCreated(
                aggregate_id=user.require_id(),
                user_id=user.require_id(),
                username=user.username,
                email=user.email,
                tenant_id=command.tenant_id,
                role=membership.role.value,
            )
        )
        return member_dict(user, membership)
