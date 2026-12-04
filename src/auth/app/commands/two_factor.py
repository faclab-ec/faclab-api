"""The user's own second factor (S9.5), from their account: see it, turn it
on, get new recovery codes, turn it off.

Changing it asks for the factors again (ASVS 7.5.1): the setup asks for the
password; turning it off or new recovery codes ask for the password and a
code of the app or a recovery code, so who lost the phone but kept the codes
moves to a new one alone. A user who must have it may turn it off too: their
next login asks for the enrollment again."""

from dataclasses import dataclass
from datetime import UTC

from wireup import injectable

from src.auth.app.repositories import UserRepository
from src.auth.app.services.password_hasher import PasswordHasher
from src.auth.app.services.two_factor import TwoFactorService, TwoFactorSetup
from src.auth.domain.entities import User
from src.auth.domain.exceptions import InvalidCredentialsError, InvalidTokenError
from src.shared.app.commands import Command, CommandHandler
from src.shared.app.queries import Query, QueryHandler


@dataclass
class GetMyTwoFactorQuery(Query):
    user_id: int = 0


@injectable(lifetime="scoped")
class GetMyTwoFactorQueryHandler(QueryHandler[GetMyTwoFactorQuery, dict]):
    def __init__(self, two_factor: TwoFactorService):
        self.two_factor = two_factor

    def _handle(self, query: GetMyTwoFactorQuery) -> dict:
        status = self.two_factor.status(query.user_id)
        return {
            "enabled": status.enabled,
            # Kept in the server's local time: answered in UTC (like sessions)
            "enabled_at": (
                status.enabled_at.astimezone(UTC) if status.enabled_at else None
            ),
            "recovery_codes_left": status.recovery_codes_left,
            "required": status.required,
        }


@dataclass
class StartTwoFactorSetupCommand(Command):
    user_id: int = 0
    password: str = ""


@injectable(lifetime="scoped")
class StartTwoFactorSetupCommandHandler(
    CommandHandler[StartTwoFactorSetupCommand, TwoFactorSetup]
):
    def __init__(
        self,
        users: UserRepository,
        hasher: PasswordHasher,
        two_factor: TwoFactorService,
    ):
        self.users = users
        self.hasher = hasher
        self.two_factor = two_factor

    def _handle(self, command: StartTwoFactorSetupCommand) -> TwoFactorSetup:
        user = _with_password(
            self.users, self.hasher, command.user_id, command.password
        )
        return self.two_factor.start(user)


@dataclass
class EnableTwoFactorCommand(Command):
    user_id: int = 0
    code: str = ""
    ip_address: str | None = None


@injectable(lifetime="scoped")
class EnableTwoFactorCommandHandler(CommandHandler[EnableTwoFactorCommand, list[str]]):
    """Confirms the setup with a code of the app; returns the recovery codes"""

    def __init__(self, users: UserRepository, two_factor: TwoFactorService):
        self.users = users
        self.two_factor = two_factor

    def _handle(self, command: EnableTwoFactorCommand) -> list[str]:
        user = _user(self.users, command.user_id)
        return self.two_factor.confirm(
            user, command.code, ip_address=command.ip_address
        )


@dataclass
class ReauthenticatedTwoFactorCommand(Command):
    """The password and one of the factor's codes"""

    user_id: int = 0
    password: str = ""
    code: str | None = None
    recovery_code: str | None = None
    ip_address: str | None = None


@dataclass
class RegenerateRecoveryCodesCommand(ReauthenticatedTwoFactorCommand):
    pass


@injectable(lifetime="scoped")
class RegenerateRecoveryCodesCommandHandler(
    CommandHandler[RegenerateRecoveryCodesCommand, list[str]]
):
    def __init__(
        self,
        users: UserRepository,
        hasher: PasswordHasher,
        two_factor: TwoFactorService,
    ):
        self.users = users
        self.hasher = hasher
        self.two_factor = two_factor

    def _handle(self, command: RegenerateRecoveryCodesCommand) -> list[str]:
        user = _reauthenticated(self.users, self.hasher, self.two_factor, command)
        return self.two_factor.new_recovery_codes(user.require_id())


@dataclass
class DisableTwoFactorCommand(ReauthenticatedTwoFactorCommand):
    pass


@injectable(lifetime="scoped")
class DisableTwoFactorCommandHandler(CommandHandler[DisableTwoFactorCommand, None]):
    def __init__(
        self,
        users: UserRepository,
        hasher: PasswordHasher,
        two_factor: TwoFactorService,
    ):
        self.users = users
        self.hasher = hasher
        self.two_factor = two_factor

    def _handle(self, command: DisableTwoFactorCommand) -> None:
        user = _reauthenticated(self.users, self.hasher, self.two_factor, command)
        self.two_factor.remove(user.require_id())


def _user(users: UserRepository, user_id: int) -> User:
    user = users.get_by_id(user_id)
    if user is None or not user.is_active:
        raise InvalidTokenError("user no longer valid")
    return user


def _with_password(
    users: UserRepository, hasher: PasswordHasher, user_id: int, password: str
) -> User:
    user = _user(users, user_id)
    if not hasher.verify(password, user.password_hash):
        raise InvalidCredentialsError("current password is incorrect")
    return user


def _reauthenticated(
    users: UserRepository,
    hasher: PasswordHasher,
    two_factor: TwoFactorService,
    command: ReauthenticatedTwoFactorCommand,
) -> User:
    user = _with_password(users, hasher, command.user_id, command.password)
    two_factor.verify(
        user,
        code=command.code,
        recovery_code=command.recovery_code,
        ip_address=command.ip_address,
    )
    return user
