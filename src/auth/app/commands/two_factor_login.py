"""The second step of a company's login (S9.5): with the token the password
step gave, the code of the user's app (or a recovery code), or the enrollment
of a user who must have the second factor and doesn't yet. Then the login ends
like one without it: a session in the only tenant, or the token to choose."""

from dataclasses import dataclass

from wireup import injectable

from src.auth.app.commands.login import LoginCompletion, LoginResult
from src.auth.app.commands.sessions import SessionDevice
from src.auth.app.repositories import UserRepository
from src.auth.app.services.token_service import TokenService
from src.auth.app.services.two_factor import TwoFactorService, TwoFactorSetup
from src.auth.domain.entities import User
from src.auth.domain.exceptions import InvalidTokenError, TwoFactorNotEnabledError
from src.auth.domain.two_factor import TwoFactorContext, TwoFactorStep
from src.shared.app.commands import Command, CommandHandler


@dataclass
class VerifyTwoFactorLoginCommand(Command):
    token: str = ""
    code: str | None = None
    recovery_code: str | None = None
    ip_address: str | None = None
    user_agent: str | None = None


@injectable(lifetime="scoped")
class VerifyTwoFactorLoginCommandHandler(
    CommandHandler[VerifyTwoFactorLoginCommand, LoginResult]
):
    def __init__(
        self,
        users: UserRepository,
        token_service: TokenService,
        two_factor: TwoFactorService,
        completion: LoginCompletion,
    ):
        self.users = users
        self.token_service = token_service
        self.two_factor = two_factor
        self.completion = completion

    def _handle(self, command: VerifyTwoFactorLoginCommand) -> LoginResult:
        user = _user_of(
            self.users, self.token_service, command.token, TwoFactorStep.VERIFY
        )
        try:
            self.two_factor.verify(
                user,
                code=command.code,
                recovery_code=command.recovery_code,
                ip_address=command.ip_address,
            )
        except TwoFactorNotEnabledError:
            # Reset since the password step: the login starts again
            raise InvalidTokenError("the second factor changed; log in again") from None
        return self.completion.complete(
            user,
            SessionDevice(user_agent=command.user_agent, ip_address=command.ip_address),
        )


@dataclass
class StartTwoFactorEnrollmentCommand(Command):
    token: str = ""


@injectable(lifetime="scoped")
class StartTwoFactorEnrollmentCommandHandler(
    CommandHandler[StartTwoFactorEnrollmentCommand, TwoFactorSetup]
):
    def __init__(
        self,
        users: UserRepository,
        token_service: TokenService,
        two_factor: TwoFactorService,
    ):
        self.users = users
        self.token_service = token_service
        self.two_factor = two_factor

    def _handle(self, command: StartTwoFactorEnrollmentCommand) -> TwoFactorSetup:
        user = _user_of(
            self.users, self.token_service, command.token, TwoFactorStep.ENROLL
        )
        return self.two_factor.start(user)


@dataclass
class EnrollTwoFactorLoginCommand(Command):
    token: str = ""
    code: str = ""
    ip_address: str | None = None
    user_agent: str | None = None


@dataclass(frozen=True)
class EnrolledLogin:
    """The recovery codes, shown once, and the login that follows"""

    recovery_codes: list[str]
    login: LoginResult


@injectable(lifetime="scoped")
class EnrollTwoFactorLoginCommandHandler(
    CommandHandler[EnrollTwoFactorLoginCommand, EnrolledLogin]
):
    def __init__(
        self,
        users: UserRepository,
        token_service: TokenService,
        two_factor: TwoFactorService,
        completion: LoginCompletion,
    ):
        self.users = users
        self.token_service = token_service
        self.two_factor = two_factor
        self.completion = completion

    def _handle(self, command: EnrollTwoFactorLoginCommand) -> EnrolledLogin:
        user = _user_of(
            self.users, self.token_service, command.token, TwoFactorStep.ENROLL
        )
        codes = self.two_factor.confirm(
            user, command.code, ip_address=command.ip_address
        )
        # The code that confirmed it is the second factor of this login
        login = self.completion.complete(
            user,
            SessionDevice(user_agent=command.user_agent, ip_address=command.ip_address),
        )
        return EnrolledLogin(recovery_codes=codes, login=login)


def _user_of(
    users: UserRepository, token_service: TokenService, token: str, step: TwoFactorStep
) -> User:
    claims = token_service.decode_two_factor(token, context=TwoFactorContext.COMPANY)
    if claims.step is not step:
        raise InvalidTokenError("invalid token")
    user = users.get_by_id(claims.sub)
    if user is None or not user.is_active:
        raise InvalidTokenError("user no longer valid")
    return user
