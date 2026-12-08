from dataclasses import dataclass
from datetime import UTC, datetime
from typing import NoReturn

from wireup import injectable

from src.auth.app.repositories import LoginFailureRepository, UserRepository
from src.auth.app.services.lockout import is_attempt_locked
from src.auth.app.services.password_hasher import PasswordHasher
from src.auth.app.services.token_service import (
    PlatformToken,
    TokenService,
    TwoFactorToken,
)
from src.auth.app.services.two_factor import TwoFactorService, TwoFactorSetup
from src.auth.domain.entities import LoginFailure, LoginLockoutPolicy, User
from src.auth.domain.exceptions import (
    InvalidTokenError,
    LoginFailedError,
    LoginLockedError,
    PasswordChangeRequiredError,
    TwoFactorNotEnabledError,
)
from src.auth.domain.two_factor import TwoFactorContext, TwoFactorStep
from src.platform_console.app.repositories import PlatformOperatorRepository
from src.shared.app.commands import Command, CommandHandler

PLATFORM = TwoFactorContext.PLATFORM


@dataclass
class PlatformLoginCommand(Command):
    username: str = ""
    password: str = ""
    ip_address: str | None = None


@dataclass(frozen=True)
class PlatformLoginResult:
    token: PlatformToken
    username: str
    display_name: str


@injectable(lifetime="scoped")
class PlatformLoginCommandHandler(CommandHandler[PlatformLoginCommand, TwoFactorToken]):
    """The password step of a platform operator's login (S8.5). Same lockout
    and failures as the companies' login; a user who is not an active operator
    fails like a wrong password, so the answer says nothing about who is an
    operator.

    The console always asks for the second factor (S9.5), whatever
    AUTH_TWO_FACTOR_ENABLED says: the answer is the token for the code, or for
    the enrollment of an operator who has none yet."""

    def __init__(
        self,
        users: UserRepository,
        operators: PlatformOperatorRepository,
        failures: LoginFailureRepository,
        lockout: LoginLockoutPolicy,
        hasher: PasswordHasher,
        token_service: TokenService,
        two_factor: TwoFactorService,
    ):
        self.users = users
        self.operators = operators
        self.failures = failures
        self.lockout = lockout
        self.hasher = hasher
        self.token_service = token_service
        self.two_factor = two_factor

    def _handle(self, command: PlatformLoginCommand) -> TwoFactorToken:
        now = datetime.now()
        if is_attempt_locked(
            self.failures, self.lockout, now, command.username, command.ip_address
        ):
            raise LoginLockedError()

        user = self.users.get_by_username(command.username)
        if user is None:
            self.hasher.verify_dummy(command.password)
            self._fail(command, now)
        valid, new_hash = self.hasher.verify_and_update(
            command.password, user.password_hash
        )
        operator = self.operators.get_by_user_id(user.require_id())
        if (
            not valid
            or not user.is_active
            or operator is None
            or not operator.is_active
        ):
            self._fail(command, now)
        if user.must_change_password:
            # A temporary password, chosen by someone else, never opens the
            # console (S9.3). Only a company's new administrator has one (an
            # operator's password is never reset by a company, S9.3, and
            # operator-create asks for a final one), so they change it first at
            # their company's login; operator-add warns about it
            raise PasswordChangeRequiredError(
                "change the temporary password before entering the console"
            )
        if new_hash is not None:
            # A hash of an older scheme, replaced now that the password is known
            user.password_hash = new_hash
            user = self.users.update(user)

        factor = self.two_factor.get(user.require_id())
        step = (
            TwoFactorStep.VERIFY
            if factor is not None and factor.is_enabled
            else TwoFactorStep.ENROLL
        )
        return self.token_service.issue_two_factor(user, context=PLATFORM, step=step)

    def _fail(self, command: PlatformLoginCommand, now: datetime) -> NoReturn:
        self.failures.add(
            LoginFailure(
                username=command.username,
                ip_address=command.ip_address,
                attempted_at=now,
            )
        )
        self.failures.purge_before(now - self.lockout.retention)
        raise LoginFailedError()


@injectable(lifetime="scoped")
class PlatformLoginSteps:
    """What the second step of the console's login shares: the operator of
    the token, checked again (still an active operator, no temporary
    password), and the end of the login"""

    def __init__(
        self,
        users: UserRepository,
        operators: PlatformOperatorRepository,
        failures: LoginFailureRepository,
        token_service: TokenService,
    ):
        self.users = users
        self.operators = operators
        self.failures = failures
        self.token_service = token_service

    def operator(self, token: str, step: TwoFactorStep) -> User:
        claims = self.token_service.decode_two_factor(token, context=PLATFORM)
        if claims.step is not step:
            raise InvalidTokenError("invalid token")
        user = self.users.get_by_id(claims.sub)
        if user is None or not user.is_active:
            raise InvalidTokenError("user no longer valid")
        operator = self.operators.get_by_user_id(user.require_id())
        if operator is None or not operator.is_active:
            raise InvalidTokenError("no longer an operator")
        if user.must_change_password:
            raise PasswordChangeRequiredError(
                "change the temporary password before entering the console"
            )
        return user

    def complete(self, user: User) -> PlatformLoginResult:
        self.failures.clear_for_username(user.username)
        user.record_login(datetime.now(UTC))
        user = self.users.update(user)
        return PlatformLoginResult(
            token=self.token_service.issue_platform_access(user),
            username=user.username,
            display_name=user.full_name or user.username,
        )


@dataclass
class PlatformVerifyTwoFactorCommand(Command):
    token: str = ""
    code: str | None = None
    recovery_code: str | None = None
    ip_address: str | None = None


@injectable(lifetime="scoped")
class PlatformVerifyTwoFactorCommandHandler(
    CommandHandler[PlatformVerifyTwoFactorCommand, PlatformLoginResult]
):
    def __init__(self, steps: PlatformLoginSteps, two_factor: TwoFactorService):
        self.steps = steps
        self.two_factor = two_factor

    def _handle(self, command: PlatformVerifyTwoFactorCommand) -> PlatformLoginResult:
        user = self.steps.operator(command.token, TwoFactorStep.VERIFY)
        try:
            self.two_factor.verify(
                user,
                code=command.code,
                recovery_code=command.recovery_code,
                ip_address=command.ip_address,
            )
        except TwoFactorNotEnabledError:
            raise InvalidTokenError("the second factor changed; log in again") from None
        return self.steps.complete(user)


@dataclass
class PlatformStartTwoFactorEnrollmentCommand(Command):
    token: str = ""


@injectable(lifetime="scoped")
class PlatformStartTwoFactorEnrollmentCommandHandler(
    CommandHandler[PlatformStartTwoFactorEnrollmentCommand, TwoFactorSetup]
):
    def __init__(self, steps: PlatformLoginSteps, two_factor: TwoFactorService):
        self.steps = steps
        self.two_factor = two_factor

    def _handle(
        self, command: PlatformStartTwoFactorEnrollmentCommand
    ) -> TwoFactorSetup:
        user = self.steps.operator(command.token, TwoFactorStep.ENROLL)
        return self.two_factor.start(user)


@dataclass
class PlatformEnrollTwoFactorCommand(Command):
    token: str = ""
    code: str = ""
    ip_address: str | None = None


@dataclass(frozen=True)
class PlatformEnrolledLogin:
    recovery_codes: list[str]
    login: PlatformLoginResult


@injectable(lifetime="scoped")
class PlatformEnrollTwoFactorCommandHandler(
    CommandHandler[PlatformEnrollTwoFactorCommand, PlatformEnrolledLogin]
):
    def __init__(self, steps: PlatformLoginSteps, two_factor: TwoFactorService):
        self.steps = steps
        self.two_factor = two_factor

    def _handle(self, command: PlatformEnrollTwoFactorCommand) -> PlatformEnrolledLogin:
        user = self.steps.operator(command.token, TwoFactorStep.ENROLL)
        codes = self.two_factor.confirm(
            user, command.code, ip_address=command.ip_address
        )
        return PlatformEnrolledLogin(
            recovery_codes=codes, login=self.steps.complete(user)
        )
