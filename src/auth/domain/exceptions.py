from src.shared.domain.exceptions import (
    AlreadyExistsError,
    ApplicationError,
    ConflictError,
)


class InvalidCredentialsError(ApplicationError):
    error_code = "INVALID_CREDENTIALS"


class TokenExpiredError(ApplicationError):
    error_code = "TOKEN_EXPIRED"


class LoginFailedError(InvalidCredentialsError):
    """Wrong username or password. The failed attempt it recorded is committed
    even though the request fails, so it counts towards the lockout."""

    commit_transaction = True

    def __init__(self, message: str = "invalid username or password"):
        super().__init__(message)


class LoginLockedError(ApplicationError):
    error_code = "LOGIN_LOCKED"

    def __init__(
        self,
        message: str = "too many failed login attempts; try again later",
    ):
        super().__init__(message)


class InvalidTokenError(ApplicationError):
    error_code = "INVALID_TOKEN"


class AuthenticationRequiredError(ApplicationError):
    """A route that needs a principal got no token (S9.4: 401, it was 403)"""

    error_code = "AUTHENTICATION_REQUIRED"

    def __init__(self, message: str = "authentication required"):
        super().__init__(message)


class SessionEndedError(ApplicationError):
    """The access token is signed and in time, but its session was closed
    (logout, a user removed or with another role or branches, a new password)
    or reached its maximum age (S9.4)"""

    error_code = "SESSION_ENDED"

    def __init__(self, message: str = "the session ended; log in again"):
        super().__init__(message)


class AuthUnavailableError(ApplicationError):
    """The state of the token's session couldn't be read: the request is
    refused (fails closed) without ending the session (S9.4)"""

    error_code = "AUTH_UNAVAILABLE"

    def __init__(self, message: str = "authentication is unavailable; try again"):
        super().__init__(message)


class TokenReusedError(ApplicationError):
    """A refresh token that was already rotated came back: it may be stolen, so
    the session is revoked. The revocation is committed with the error."""

    error_code = "TOKEN_REUSED"
    commit_transaction = True

    def __init__(self, message: str = "refresh token already used; log in again"):
        super().__init__(message)


class PermissionDeniedError(ApplicationError):
    error_code = "PERMISSION_DENIED"


class IntegrationNotAllowedError(ApplicationError):
    """An integration's access token on a route of the frontend (/api/admin,
    /api/pos, /api/auth): those are the internal contract, integrations use the
    public API (S6.2, ADR-0008)"""

    error_code = "INTEGRATION_NOT_ALLOWED"

    def __init__(self, message: str = "integration clients can't use the internal API"):
        super().__init__(message)


class PlatformNotAllowedError(ApplicationError):
    """A platform operator's token on a route of a company (/api/admin,
    /api/pos, /api/v1): the console only reaches /api/platform (S8.5)"""

    error_code = "PLATFORM_NOT_ALLOWED"

    def __init__(self, message: str = "platform tokens can't use the companies' API"):
        super().__init__(message)


class PlatformConsoleDisabledError(ApplicationError):
    """PLATFORM_CONSOLE_ENABLED is off"""

    error_code = "PLATFORM_CONSOLE_DISABLED"

    def __init__(self, message: str = "the platform console is disabled"):
        super().__init__(message)


class InsufficientScopeError(ApplicationError):
    """The integration's token lacks a scope the route needs"""

    error_code = "INSUFFICIENT_SCOPE"

    def __init__(self, missing: list[str]):
        super().__init__(f"missing scopes: {missing}")


class PasswordChangeRequiredError(ApplicationError):
    error_code = "PASSWORD_CHANGE_REQUIRED"


class TenantRequiredError(ApplicationError):
    """An access token without a tenant (`tid`): issued before tenants existed
    or by something else. The client has to log in again."""

    error_code = "TENANT_REQUIRED"

    def __init__(self, message: str = "the token has no tenant; log in again"):
        super().__init__(message)


class NoActiveTenantError(ApplicationError):
    """Right credentials, but no active membership in an active tenant"""

    error_code = "NO_ACTIVE_TENANT"

    def __init__(self, message: str = "the user has no active tenant"):
        super().__init__(message)


class TenantAccessDeniedError(ApplicationError):
    error_code = "TENANT_ACCESS_DENIED"

    def __init__(self, message: str = "the user has no access to this tenant"):
        super().__init__(message)


class BranchAccessDeniedError(ApplicationError):
    """`X-Branch-Id` names a branch the user can't enter (claim `bids`)"""

    error_code = "BRANCH_ACCESS_DENIED"

    def __init__(self, message: str = "the user has no access to this branch"):
        super().__init__(message)


class InvalidBranchHeaderError(ApplicationError):
    error_code = "INVALID_BRANCH_HEADER"

    def __init__(self, message: str = "X-Branch-Id must be a branch id"):
        super().__init__(message)


class BranchRequiredError(ApplicationError):
    """A branch operation without `X-Branch-Id`"""

    error_code = "BRANCH_REQUIRED"

    def __init__(self, message: str = "this operation needs the X-Branch-Id header"):
        super().__init__(message)


class UsernameAlreadyExistsError(AlreadyExistsError):
    error_code = "USERNAME_ALREADY_EXISTS"

    def __init__(self, message: str = "username already exists"):
        super().__init__(message)


class EmailAlreadyExistsError(AlreadyExistsError):
    error_code = "EMAIL_ALREADY_EXISTS"

    def __init__(self, message: str = "email already exists"):
        super().__init__(message)


class LastAdminError(ConflictError):
    """Deactivating or demoting this user would leave the tenant without an
    active admin"""

    error_code = "LAST_ADMIN"

    def __init__(self, user_id: int):
        super().__init__(
            "the last active admin of the tenant cannot be deactivated or change role",
            detail=f"user_id={user_id}",
        )


class UserInOtherTenantsError(ConflictError):
    """The password and the name are the same in every tenant, so the admin of
    one tenant can't change them for a user who also works in another."""

    error_code = "USER_IN_OTHER_TENANTS"

    def __init__(
        self,
        user_id: int,
        message: str = (
            "the user also belongs to another tenant; their password and name "
            "can't be changed from this one"
        ),
    ):
        super().__init__(message, detail=f"user_id={user_id}")


class InvalidTwoFactorCodeError(ApplicationError):
    """A second-factor code (TOTP or recovery) that is wrong, expired or already
    used (S9.5). It counts towards the login lockout like a wrong password, so
    the failure it recorded is committed with the error."""

    error_code = "INVALID_TWO_FACTOR_CODE"
    commit_transaction = True

    def __init__(self, message: str = "invalid, expired or already used code"):
        super().__init__(message)


class TwoFactorRequiredError(ApplicationError):
    """The user must have the second factor to do this: open a session in a
    tenant where their role requires it, or turn it off while required (S9.5)"""

    error_code = "TWO_FACTOR_REQUIRED"

    def __init__(self, message: str = "turn on the second factor (TOTP) first"):
        super().__init__(message)


class TwoFactorAlreadyEnabledError(ConflictError):
    error_code = "TWO_FACTOR_ALREADY_ENABLED"

    def __init__(self):
        super().__init__(
            "the second factor is already on; turn it off or reset it first"
        )


class TwoFactorNotEnabledError(ConflictError):
    error_code = "TWO_FACTOR_NOT_ENABLED"

    def __init__(self, detail: str | None = None):
        super().__init__("the user has no second factor", detail=detail)


class TwoFactorSetupRequiredError(ConflictError):
    """A code to confirm an enrollment that was never started"""

    error_code = "TWO_FACTOR_SETUP_REQUIRED"

    def __init__(self):
        super().__init__("start the second factor's setup first")


class OwnTwoFactorResetError(ConflictError):
    """An admin can't reset their own second factor: that would skip it. They
    turn it off from their account, with their password and a code"""

    error_code = "CANNOT_RESET_OWN_TWO_FACTOR"

    def __init__(self):
        super().__init__(
            "you can't reset your own second factor; turn it off from your account"
        )
