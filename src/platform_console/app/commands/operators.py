"""The platform's team (S8.5, ADR-0013): an operator is a global user with a
row in `platform_operators`, without any company. A fresh platform has no
user at all, so its first operator is created here, from the server's CLI,
never over HTTP."""

from dataclasses import dataclass

from wireup import injectable

from src.auth.app.repositories import UserRepository
from src.auth.app.services.password_hasher import PasswordHasher
from src.auth.app.services.password_policy import PasswordPolicy
from src.auth.domain.entities import User
from src.auth.domain.exceptions import (
    EmailAlreadyExistsError,
    UsernameAlreadyExistsError,
)
from src.platform_console.app.repositories import PlatformOperatorRepository
from src.platform_console.domain.entities import PlatformOperator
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
            raise EmailAlreadyExistsError(f"email '{command.email}' already exists")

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
