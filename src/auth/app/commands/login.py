from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import NoReturn

from wireup import injectable

from src.auth.app.commands.sessions import (
    OpenedSession,
    SessionDevice,
    branch_limit,
    open_session,
)
from src.auth.app.repositories import (
    AuthSessionRepository,
    LoginFailureRepository,
    UserRepository,
)
from src.auth.app.services.lockout import is_attempt_locked
from src.auth.app.services.password_hasher import PasswordHasher
from src.auth.app.services.token_service import (
    SelectionToken,
    TokenService,
    TwoFactorToken,
)
from src.auth.app.services.two_factor import TwoFactorService
from src.auth.domain.entities import (
    LoginFailure,
    LoginLockoutPolicy,
    SessionPolicy,
    User,
)
from src.auth.domain.events import UserLoggedIn
from src.auth.domain.exceptions import (
    LoginFailedError,
    LoginLockedError,
    NoActiveTenantError,
)
from src.auth.domain.two_factor import TwoFactorContext, TwoFactorPolicy
from src.shared.app.commands import Command, CommandHandler
from src.shared.app.events import EventPublisher
from src.tenancy.app.repositories import MembershipRepository
from src.tenancy.app.types import TenantAccess


@dataclass
class LoginCommand(Command):
    username: str = ""
    password: str = ""
    ip_address: str | None = None
    user_agent: str | None = None


@dataclass(frozen=True)
class LoginResult:
    """Con una sola empresa, la sesión abierta en ella; con varias, el token
    para elegir una y la lista. Si falta el segundo factor (S9.5), solo el
    token para darlo"""

    session: OpenedSession | None = None
    selection: SelectionToken | None = None
    tenants: list[TenantAccess] = field(default_factory=list)
    two_factor: TwoFactorToken | None = None


@injectable(lifetime="scoped")
class LoginCompletion:
    """Lo que hace un login cuando ya se comprobaron todos sus factores: limpia
    las fallas del usuario, registra el ingreso y abre la sesión en su única
    empresa o entrega el token para elegir una."""

    def __init__(
        self,
        users: UserRepository,
        session_repo: AuthSessionRepository,
        failure_repo: LoginFailureRepository,
        memberships: MembershipRepository,
        sessions: SessionPolicy,
        token_service: TokenService,
        event_publisher: EventPublisher,
    ):
        self.users = users
        self.session_repo = session_repo
        self.failure_repo = failure_repo
        self.memberships = memberships
        self.sessions = sessions
        self.token_service = token_service
        self.event_publisher = event_publisher

    def complete(
        self,
        user: User,
        device: SessionDevice,
        accesses: list[TenantAccess] | None = None,
    ) -> LoginResult:
        now = datetime.now()
        if accesses is None:
            accesses = self.memberships.active_accesses(user.require_id())
        if not accesses:
            raise NoActiveTenantError()

        # Only once every factor was right: a right password alone doesn't
        # wipe the failed codes (S9.5)
        self.failure_repo.clear_for_username(user.username)
        user.record_login(datetime.now(UTC))
        user = self.users.update(user)

        self.event_publisher.publish(
            UserLoggedIn(
                aggregate_id=user.require_id(),
                user_id=user.require_id(),
                username=user.username,
            )
        )

        if len(accesses) > 1:
            return LoginResult(
                selection=self.token_service.issue_selection(user), tenants=accesses
            )
        access = accesses[0]
        return LoginResult(
            session=open_session(
                self.session_repo,
                self.token_service,
                self.sessions,
                user,
                access.membership,
                access.tenant,
                now,
                branch_ids=branch_limit(self.memberships, access.membership),
                device=device,
            )
        )


@injectable(lifetime="scoped")
class LoginCommandHandler(CommandHandler[LoginCommand, LoginResult]):
    """La contraseña; después, el segundo factor si el usuario lo tiene o se
    le exige (S9.5), o el resto del login"""

    def __init__(
        self,
        repo: UserRepository,
        failure_repo: LoginFailureRepository,
        memberships: MembershipRepository,
        lockout: LoginLockoutPolicy,
        hasher: PasswordHasher,
        token_service: TokenService,
        two_factor_policy: TwoFactorPolicy,
        two_factor: TwoFactorService,
        completion: LoginCompletion,
    ):
        self.repo = repo
        self.failure_repo = failure_repo
        self.memberships = memberships
        self.lockout = lockout
        self.hasher = hasher
        self.token_service = token_service
        self.two_factor_policy = two_factor_policy
        self.two_factor = two_factor
        self.completion = completion

    def _handle(self, command: LoginCommand) -> LoginResult:
        now = datetime.now()
        # While locked nothing is checked or recorded, so the lock ends on time
        # even if the attempts keep coming
        if is_attempt_locked(
            self.failure_repo, self.lockout, now, command.username, command.ip_address
        ):
            raise LoginLockedError()

        user = self.repo.get_by_username(command.username)
        if user is None:
            self.hasher.verify_dummy(command.password)
            self._fail(command, now)
        valid, new_hash = self.hasher.verify_and_update(
            command.password, user.password_hash
        )
        if not valid or not user.is_active:
            self._fail(command, now)
        if new_hash is not None:
            # A hash of an older scheme, replaced now that the password is
            # known: saved here, the second factor's step never sees it
            user.password_hash = new_hash
            user = self.repo.update(user)

        # Right password, so it's not a failure; but there's nowhere to go
        accesses = self.memberships.active_accesses(user.require_id())
        if not accesses:
            raise NoActiveTenantError()

        step = self.two_factor_policy.asks(
            self.two_factor.get(user.require_id()),
            self.two_factor.required(
                user.require_id(),
                roles=[access.membership.role for access in accesses],
            ),
        )
        if step is not None:
            return LoginResult(
                two_factor=self.token_service.issue_two_factor(
                    user, context=TwoFactorContext.COMPANY, step=step
                )
            )
        return self.completion.complete(
            user,
            SessionDevice(user_agent=command.user_agent, ip_address=command.ip_address),
            accesses,
        )

    def _fail(self, command: LoginCommand, now: datetime) -> NoReturn:
        self.failure_repo.add(
            LoginFailure(
                username=command.username,
                ip_address=command.ip_address,
                attempted_at=now,
            )
        )
        self.failure_repo.purge_before(now - self.lockout.retention)
        raise LoginFailedError()
