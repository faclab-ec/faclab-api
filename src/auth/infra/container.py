from src.auth.app.commands.activate_user import ActivateUserCommandHandler
from src.auth.app.commands.admin_reset_password import AdminResetPasswordCommandHandler
from src.auth.app.commands.change_password import ChangePasswordCommandHandler
from src.auth.app.commands.create_user import CreateUserCommandHandler
from src.auth.app.commands.deactivate_user import DeactivateUserCommandHandler
from src.auth.app.commands.login import LoginCommandHandler, LoginCompletion
from src.auth.app.commands.logout import LogoutCommandHandler
from src.auth.app.commands.my_sessions import (
    ListMySessionsQueryHandler,
    RevokeMySessionsCommandHandler,
)
from src.auth.app.commands.refresh_token import RefreshTokenCommandHandler
from src.auth.app.commands.reset_two_factor import ResetTwoFactorCommandHandler
from src.auth.app.commands.revoke_user_sessions import RevokeUserSessionsCommandHandler
from src.auth.app.commands.select_tenant import SelectTenantCommandHandler
from src.auth.app.commands.set_user_branches import SetUserBranchesCommandHandler
from src.auth.app.commands.two_factor import (
    DisableTwoFactorCommandHandler,
    EnableTwoFactorCommandHandler,
    GetMyTwoFactorQueryHandler,
    RegenerateRecoveryCodesCommandHandler,
    StartTwoFactorSetupCommandHandler,
)
from src.auth.app.commands.two_factor_login import (
    EnrollTwoFactorLoginCommandHandler,
    StartTwoFactorEnrollmentCommandHandler,
    VerifyTwoFactorLoginCommandHandler,
)
from src.auth.app.commands.update_user_profile import UpdateUserProfileCommandHandler
from src.auth.app.commands.update_user_role import UpdateUserRoleCommandHandler
from src.auth.app.queries.get_my_tenants import GetMyTenantsQueryHandler
from src.auth.app.queries.get_user_branches import GetUserBranchesQueryHandler
from src.auth.app.queries.get_users import (
    GetUserByIdQueryHandler,
    ListUsersQueryHandler,
)
from src.auth.app.services.password_policy import PasswordPolicy
from src.auth.app.services.two_factor import TwoFactorService
from src.auth.infra.common_passwords import LocalCommonPasswords
from src.auth.infra.lockout import (
    login_lockout_policy,
    session_policy,
    two_factor_policy,
)
from src.auth.infra.mappers import (
    AuthSessionMapper,
    LoginFailureMapper,
    TwoFactorMapper,
    UserMapper,
)
from src.auth.infra.password_hasher import BcryptPasswordHasher
from src.auth.infra.repositories import (
    SqlAlchemyAuthSessionRepository,
    SqlAlchemyLoginFailureRepository,
    SqlAlchemyTwoFactorRepository,
    SqlAlchemyUserRepository,
)
from src.auth.infra.signing_keys import jwt_keys
from src.auth.infra.token_service import JwtTokenService
from src.auth.infra.two_factor_codes import CryptographyTwoFactorCodes

INJECTABLES = [
    UserMapper,
    AuthSessionMapper,
    LoginFailureMapper,
    TwoFactorMapper,
    login_lockout_policy,
    session_policy,
    two_factor_policy,
    CryptographyTwoFactorCodes,
    BcryptPasswordHasher,
    LocalCommonPasswords,
    PasswordPolicy,
    jwt_keys,
    JwtTokenService,
    SqlAlchemyUserRepository,
    SqlAlchemyAuthSessionRepository,
    SqlAlchemyLoginFailureRepository,
    SqlAlchemyTwoFactorRepository,
    TwoFactorService,
    CreateUserCommandHandler,
    LoginCompletion,
    LoginCommandHandler,
    VerifyTwoFactorLoginCommandHandler,
    StartTwoFactorEnrollmentCommandHandler,
    EnrollTwoFactorLoginCommandHandler,
    GetMyTwoFactorQueryHandler,
    StartTwoFactorSetupCommandHandler,
    EnableTwoFactorCommandHandler,
    RegenerateRecoveryCodesCommandHandler,
    DisableTwoFactorCommandHandler,
    LogoutCommandHandler,
    RefreshTokenCommandHandler,
    SelectTenantCommandHandler,
    ChangePasswordCommandHandler,
    UpdateUserRoleCommandHandler,
    UpdateUserProfileCommandHandler,
    DeactivateUserCommandHandler,
    ActivateUserCommandHandler,
    AdminResetPasswordCommandHandler,
    SetUserBranchesCommandHandler,
    RevokeUserSessionsCommandHandler,
    ResetTwoFactorCommandHandler,
    ListMySessionsQueryHandler,
    RevokeMySessionsCommandHandler,
    GetUserBranchesQueryHandler,
    ListUsersQueryHandler,
    GetUserByIdQueryHandler,
    GetMyTenantsQueryHandler,
]
