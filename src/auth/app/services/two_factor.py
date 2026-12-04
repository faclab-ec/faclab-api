"""The second factor of a user (S9.5, docs/auth-spec.md): its enrollment, its
codes and its recovery codes, shared by the login (companies and console) and
the user's own security page.

A wrong code counts like a wrong password: it is a `login_failures` row of the
username and the client IP, so the same lockout stops a brute force of codes,
checked before the code. The factor's row is locked while a code is checked,
so two requests with the same code take turns and only the first works
(ASVS 6.5.1)."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import NoReturn

from wireup import injectable

from src.auth.app.repositories import LoginFailureRepository, TwoFactorRepository
from src.auth.app.services.lockout import is_attempt_locked
from src.auth.app.services.two_factor_codes import TwoFactorCodes
from src.auth.domain.entities import LoginFailure, LoginLockoutPolicy, Role, User
from src.auth.domain.exceptions import (
    InvalidTwoFactorCodeError,
    LoginLockedError,
    TwoFactorAlreadyEnabledError,
    TwoFactorNotEnabledError,
    TwoFactorSetupRequiredError,
)
from src.auth.domain.two_factor import RECOVERY_CODE_COUNT, TwoFactor, TwoFactorPolicy
from src.shared.app.platform import PlatformOperators
from src.shared.app.secrets import SecretBox
from src.tenancy.app.repositories import MembershipRepository


@dataclass(frozen=True)
class TwoFactorSetup:
    """What the user's authenticator app needs: the seed by hand or the QR.
    Shown once; the seed is kept encrypted"""

    secret: str
    otpauth_uri: str
    qr_svg: str


@dataclass(frozen=True)
class TwoFactorStatus:
    enabled: bool
    enabled_at: datetime | None
    recovery_codes_left: int
    # Whether the user must have it (a role or being an operator)
    required: bool


@injectable(lifetime="scoped")
class TwoFactorService:
    def __init__(
        self,
        repo: TwoFactorRepository,
        failures: LoginFailureRepository,
        lockout: LoginLockoutPolicy,
        policy: TwoFactorPolicy,
        memberships: MembershipRepository,
        operators: PlatformOperators,
        box: SecretBox,
        codes: TwoFactorCodes,
    ):
        self.repo = repo
        self.failures = failures
        self.lockout = lockout
        self.policy = policy
        self.memberships = memberships
        self.operators = operators
        self.box = box
        self.codes = codes

    def get(self, user_id: int) -> TwoFactor | None:
        return self.repo.get(user_id)

    def required(self, user_id: int, roles: Iterable[Role] | None = None) -> bool:
        """Whether the user must have it in the companies: a role of the
        policy in one of their active tenants (`roles`, read when not given),
        or being an active platform operator"""
        if roles is None:
            roles = [
                access.membership.role
                for access in self.memberships.active_accesses(user_id)
            ]
        return self.policy.required(
            roles, operator=self.operators.is_active_operator(user_id)
        )

    def status(self, user_id: int) -> TwoFactorStatus:
        factor = self.repo.get(user_id)
        enabled = factor is not None and factor.is_enabled
        return TwoFactorStatus(
            enabled=enabled,
            enabled_at=factor.enabled_at if factor is not None else None,
            recovery_codes_left=self.repo.unused_count(user_id) if enabled else 0,
            required=self.required(user_id),
        )

    def start(self, user: User) -> TwoFactorSetup:
        """A new seed, pending until a code confirms it; it replaces a pending
        one. A factor already on has to be turned off or reset first"""
        current = self.repo.get_for_update(user.require_id())
        if current is not None and current.is_enabled:
            raise TwoFactorAlreadyEnabledError()
        secret = self.codes.new_secret()
        self.repo.save(
            TwoFactor(
                user_id=user.require_id(), secret_ciphertext=self.box.seal(secret)
            )
        )
        uri = self.codes.provisioning_uri(secret, user.username)
        return TwoFactorSetup(
            secret=secret, otpauth_uri=uri, qr_svg=self.codes.qr_svg(uri)
        )

    def confirm(self, user: User, code: str, *, ip_address: str | None) -> list[str]:
        """Turns the pending factor on with a code of the app and returns the
        recovery codes, shown once"""
        now = datetime.now()
        self._ensure_unlocked(user, ip_address, now)
        factor = self.repo.get_for_update(user.require_id())
        if factor is None:
            raise TwoFactorSetupRequiredError()
        if factor.is_enabled:
            raise TwoFactorAlreadyEnabledError()
        step = self.codes.matching_step(self._secret(factor), code)
        if step is None:
            self._fail(user, ip_address, now)
        factor.enable(now, step)
        self.repo.save(factor)
        return self.new_recovery_codes(user.require_id())

    def verify(
        self,
        user: User,
        *,
        code: str | None = None,
        recovery_code: str | None = None,
        ip_address: str | None = None,
    ) -> None:
        """Checks a code of the user's app or one of their recovery codes;
        either works once. Raises `TwoFactorNotEnabledError` when the user has
        no factor on"""
        now = datetime.now()
        self._ensure_unlocked(user, ip_address, now)
        factor = self.repo.get_for_update(user.require_id())
        if factor is None or not factor.is_enabled:
            raise TwoFactorNotEnabledError()
        if code:
            step = self.codes.matching_step(
                self._secret(factor), code, after=factor.last_used_step
            )
            if step is None:
                self._fail(user, ip_address, now)
            factor.accept(step)
            self.repo.save(factor)
            return
        if recovery_code and self.repo.use_code(
            user.require_id(), self.codes.hash_recovery_code(recovery_code), now
        ):
            return
        self._fail(user, ip_address, now)

    def new_recovery_codes(self, user_id: int) -> list[str]:
        """New recovery codes; the previous ones stop working"""
        codes = self.codes.new_recovery_codes(RECOVERY_CODE_COUNT)
        self.repo.replace_codes(
            user_id, [self.codes.hash_recovery_code(code) for code in codes]
        )
        return codes

    def remove(self, user_id: int) -> bool:
        """The factor and the recovery codes go; whether there was one"""
        return self.repo.delete_for_user(user_id)

    def _secret(self, factor: TwoFactor) -> str:
        return self.box.open(factor.secret_ciphertext)

    def _ensure_unlocked(
        self, user: User, ip_address: str | None, now: datetime
    ) -> None:
        if is_attempt_locked(
            self.failures, self.lockout, now, user.username, ip_address
        ):
            raise LoginLockedError()

    def _fail(self, user: User, ip_address: str | None, now: datetime) -> NoReturn:
        self.failures.add(
            LoginFailure(
                username=user.username, ip_address=ip_address, attempted_at=now
            )
        )
        self.failures.purge_before(now - self.lockout.retention)
        raise InvalidTwoFactorCodeError()
