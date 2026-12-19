"""The platform's team (S8.5, ADR-0013): an operator is a global user with a
row in `platform_operators`, without any company. A fresh platform has no
user at all, so its first operator is created here, from the server's CLI,
never over HTTP."""

from dataclasses import dataclass
from datetime import datetime

from wireup import injectable

from src.auth.app.repositories import (
    AuthSessionRepository,
    LoginFailureRepository,
    UserRepository,
)
from src.auth.app.services.password_hasher import PasswordHasher
from src.auth.app.services.password_policy import PasswordPolicy
from src.auth.domain.entities import User
from src.auth.domain.exceptions import (
    EmailAlreadyExistsError,
    UsernameAlreadyExistsError,
)
from src.platform_console.app.repositories import PlatformOperatorRepository
from src.platform_console.domain.entities import PlatformOperator
from src.platform_console.domain.exceptions import PlatformOperatorNotFoundError
from src.shared.app.commands import Command, CommandHandler
from src.shared.domain.value_objects import Email


@dataclass
class CreatePlatformOperatorCommand(Command):
    username: str
    email: str
    password: str
    full_name: str | None = None


@injectable(lifetime="scoped")
class CreatePlatformOperatorCommandHandler(
    CommandHandler[CreatePlatformOperatorCommand, dict]
):
    """Creates a user that belongs to no company and lets it log into the
    console. The password is the operator's own, checked by the policy and
    never temporary: the console refuses a temporary one and an operator
    without a company has nowhere else to change it. An existing user becomes
    an operator with `operator-add` instead."""

    def __init__(
        self,
        users: UserRepository,
        operators: PlatformOperatorRepository,
        hasher: PasswordHasher,
        passwords: PasswordPolicy,
    ):
        self.users = users
        self.operators = operators
        self.hasher = hasher
        self.passwords = passwords

    def _handle(self, command: CreatePlatformOperatorCommand) -> dict:
        Email(command.email)
        self.passwords.ensure(
            command.password,
            username=command.username,
            email=command.email,
            full_name=command.full_name,
        )
        if self.users.get_by_username(command.username) is not None:
            raise UsernameAlreadyExistsError(
                f"username '{command.username}' already exists"
            )
        if self.users.get_by_email(command.email) is not None:
            # Without the email: the message reaches the log (S8.7)
            raise EmailAlreadyExistsError("email already exists")

        user = User(
            username=command.username,
            email=command.email,
            password_hash=self.hasher.hash(command.password),
        )
        user.rename(command.full_name)
        user = self.users.create(user)
        operator = self.operators.create(PlatformOperator(user_id=user.require_id()))
        return {
            "user_id": user.require_id(),
            "username": user.username,
            "operator_id": operator.require_id(),
        }


@dataclass
class ResetOperatorPasswordCommand(Command):
    username: str
    password: str


@injectable(lifetime="scoped")
class ResetOperatorPasswordCommandHandler(
    CommandHandler[ResetOperatorPasswordCommand, dict]
):
    """A new password for an operator who forgot theirs (QA FQA-H-6), from the
    server's CLI: no company may reset it (`USER_IS_PLATFORM_OPERATOR`) and the
    console asks the current one. Only for a user with a row in
    `platform_operators`, active or not; another user's password is their
    companies' business.

    The password is the operator's own, never temporary: the console refuses a
    temporary one. Whoever knew the old one is logged out everywhere, and a
    lockout from the forgotten attempts ends, so they can log in right away.
    The second factor stays: a new password doesn't prove the phone (ASVS
    6.4.3); `two-factor-reset` is apart."""

    def __init__(
        self,
        users: UserRepository,
        operators: PlatformOperatorRepository,
        sessions: AuthSessionRepository,
        failures: LoginFailureRepository,
        hasher: PasswordHasher,
        passwords: PasswordPolicy,
    ):
        self.users = users
        self.operators = operators
        self.sessions = sessions
        self.failures = failures
        self.hasher = hasher
        self.passwords = passwords

    def _handle(self, command: ResetOperatorPasswordCommand) -> dict:
        user = self.users.get_by_username(command.username)
        if user is None or self.operators.get_by_user_id(user.require_id()) is None:
            raise PlatformOperatorNotFoundError()
        self.passwords.ensure(
            command.password,
            username=user.username,
            email=user.email,
            full_name=user.full_name,
        )

        user.change_password(self.hasher.hash(command.password))
        user = self.users.update(user)
        revoked = self.sessions.revoke_all_for_user(user.require_id(), datetime.now())
        self.failures.clear_for_username(user.username)
        return {"user_id": user.require_id(), "sessions": revoked}
