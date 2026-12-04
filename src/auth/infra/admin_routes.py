from fastapi import APIRouter, Depends
from wireup import Injected

from src.auth.app.commands.activate_user import (
    ActivateUserCommand,
    ActivateUserCommandHandler,
)
from src.auth.app.commands.admin_reset_password import (
    AdminResetPasswordCommand,
    AdminResetPasswordCommandHandler,
)
from src.auth.app.commands.create_user import (
    CreateUserCommand,
    CreateUserCommandHandler,
)
from src.auth.app.commands.deactivate_user import (
    DeactivateUserCommand,
    DeactivateUserCommandHandler,
)
from src.auth.app.commands.reset_two_factor import (
    ResetTwoFactorCommand,
    ResetTwoFactorCommandHandler,
)
from src.auth.app.commands.revoke_user_sessions import (
    RevokeUserSessionsCommand,
    RevokeUserSessionsCommandHandler,
)
from src.auth.app.commands.set_user_branches import (
    SetUserBranchesCommand,
    SetUserBranchesCommandHandler,
)
from src.auth.app.commands.update_user_profile import (
    UpdateUserProfileCommand,
    UpdateUserProfileCommandHandler,
)
from src.auth.app.commands.update_user_role import (
    UpdateUserRoleCommand,
    UpdateUserRoleCommandHandler,
)
from src.auth.app.queries.get_user_branches import (
    GetUserBranchesQuery,
    GetUserBranchesQueryHandler,
)
from src.auth.app.queries.get_users import (
    GetUserByIdQuery,
    GetUserByIdQueryHandler,
    ListUsersQuery,
    ListUsersQueryHandler,
)
from src.auth.domain.entities import AuthenticatedUser
from src.auth.domain.permissions import Permission
from src.auth.infra.dependencies import require_permission
from src.auth.infra.validators import (
    AdminResetPasswordRequest,
    CreateUserRequest,
    UpdateUserProfileRequest,
    UpdateUserRoleRequest,
    UserBranchesRequest,
    UserBranchesResponse,
    UserQueryParams,
    UserResponse,
    UserSessionsRevokedResponse,
)
from src.shared.infra.dependencies import get_meta
from src.shared.infra.validators import (
    RESPONSES_COMMAND,
    RESPONSES_LIST,
    RESPONSES_QUERY,
    DataResponse,
    Meta,
    PaginatedDataResponse,
)

# The same callable in the route's dependencies and in its `caller` parameter,
# so FastAPI runs it once per request
_manage = require_permission(Permission.USER_MANAGE)
_perm = [Depends(_manage)]


class UserAdminRouter:
    def __init__(self):
        self.router = APIRouter()
        self._setup_routes()

    def _setup_routes(self):
        self.router.get(
            "",
            response_model=PaginatedDataResponse[UserResponse],
            summary="List the users of the caller's tenant",
            responses=RESPONSES_LIST,
            dependencies=_perm,
        )(self.list_users)
        self.router.get(
            "/{user_id}",
            response_model=DataResponse[UserResponse],
            summary="Get user by ID",
            responses=RESPONSES_QUERY,
            dependencies=_perm,
        )(self.get_user)
        self.router.post(
            "",
            response_model=DataResponse[UserResponse],
            summary="Create a user in the caller's tenant",
            responses=RESPONSES_COMMAND,
            dependencies=_perm,
        )(self.create_user)
        self.router.put(
            "/{user_id}/role",
            response_model=DataResponse[UserResponse],
            summary="Update the user's role in the caller's tenant",
            responses=RESPONSES_COMMAND,
            dependencies=_perm,
        )(self.update_role)
        self.router.get(
            "/{user_id}/branches",
            response_model=DataResponse[UserBranchesResponse],
            summary="Get the branches the user is limited to",
            responses=RESPONSES_QUERY,
            dependencies=_perm,
        )(self.get_branches)
        self.router.put(
            "/{user_id}/branches",
            response_model=DataResponse[UserBranchesResponse],
            summary="Limit the user to some branches of the caller's tenant",
            responses=RESPONSES_COMMAND,
            dependencies=_perm,
        )(self.set_branches)
        self.router.put(
            "/{user_id}/profile",
            response_model=DataResponse[UserResponse],
            summary="Update the user's full name (shown as author of documents)",
            responses=RESPONSES_COMMAND,
            dependencies=_perm,
        )(self.update_profile)
        self.router.post(
            "/{user_id}/activate",
            response_model=DataResponse[UserResponse],
            summary="Give the user back access to the caller's tenant",
            responses=RESPONSES_COMMAND,
            dependencies=_perm,
        )(self.activate)
        self.router.post(
            "/{user_id}/deactivate",
            response_model=DataResponse[UserResponse],
            summary="Remove the user's access to the caller's tenant",
            responses=RESPONSES_COMMAND,
            dependencies=_perm,
        )(self.deactivate)
        self.router.post(
            "/{user_id}/reset-password",
            response_model=DataResponse[UserResponse],
            summary="Reset a user's password (forces must-change on next action)",
            responses=RESPONSES_COMMAND,
            dependencies=_perm,
        )(self.reset_password)
        self.router.post(
            "/{user_id}/revoke-sessions",
            response_model=DataResponse[UserSessionsRevokedResponse],
            summary="Close every session of the user in the caller's tenant",
            description=(
                "Its access tokens stop working within seconds (S9.4); the user "
                "logs in again. Audited as `user.sessions_revoked`."
            ),
            responses=RESPONSES_COMMAND,
            dependencies=_perm,
        )(self.revoke_sessions)
        self.router.post(
            "/{user_id}/reset-two-factor",
            response_model=DataResponse[UserResponse],
            summary="Remove a user's second factor (a lost phone)",
            description=(
                "The user sets it up again at their next login; every session "
                "of theirs ends. Check who is asking first. Audited as "
                "`user.two_factor_reset`. Without one: `TWO_FACTOR_NOT_ENABLED` "
                "(409); your own: `CANNOT_RESET_OWN_TWO_FACTOR` (409); a user of "
                "other tenants too: `USER_IN_OTHER_TENANTS` (409); a platform "
                "operator: `USER_IS_PLATFORM_OPERATOR` (409)."
            ),
            responses=RESPONSES_COMMAND,
            dependencies=_perm,
        )(self.reset_two_factor)

    def list_users(
        self,
        handler: Injected[ListUsersQueryHandler],
        query_params: UserQueryParams = Depends(),
        caller: AuthenticatedUser = Depends(_manage),
        meta: Meta = Depends(get_meta),
    ) -> PaginatedDataResponse[UserResponse]:
        result = handler.handle(
            ListUsersQuery(
                tenant_id=caller.tenant_id,
                **query_params.model_dump(exclude_none=True),
            )
        )
        return PaginatedDataResponse(
            data=[UserResponse.model_validate(u) for u in result["items"]],
            meta=meta.with_pagination(
                total=result["total"],
                limit=result["limit"],
                offset=result["offset"],
            ),
        )

    def get_user(
        self,
        handler: Injected[GetUserByIdQueryHandler],
        user_id: int,
        caller: AuthenticatedUser = Depends(_manage),
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[UserResponse]:
        result = handler.handle(
            GetUserByIdQuery(tenant_id=caller.tenant_id, user_id=user_id)
        )
        return DataResponse(data=UserResponse.model_validate(result), meta=meta)

    def create_user(
        self,
        handler: Injected[CreateUserCommandHandler],
        body: CreateUserRequest,
        caller: AuthenticatedUser = Depends(_manage),
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[UserResponse]:
        result = handler.handle(
            CreateUserCommand(
                tenant_id=caller.tenant_id,
                username=body.username,
                email=body.email,
                password=body.password,
                role=body.role,
                full_name=body.full_name,
            )
        )
        return DataResponse(data=UserResponse.model_validate(result), meta=meta)

    def update_role(
        self,
        handler: Injected[UpdateUserRoleCommandHandler],
        user_id: int,
        body: UpdateUserRoleRequest,
        caller: AuthenticatedUser = Depends(_manage),
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[UserResponse]:
        result = handler.handle(
            UpdateUserRoleCommand(
                tenant_id=caller.tenant_id, user_id=user_id, role=body.role
            )
        )
        return DataResponse(data=UserResponse.model_validate(result), meta=meta)

    def get_branches(
        self,
        handler: Injected[GetUserBranchesQueryHandler],
        user_id: int,
        caller: AuthenticatedUser = Depends(_manage),
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[UserBranchesResponse]:
        """An empty list means the user may enter every branch."""
        result = handler.handle(
            GetUserBranchesQuery(tenant_id=caller.tenant_id, user_id=user_id)
        )
        return DataResponse(data=UserBranchesResponse.model_validate(result), meta=meta)

    def set_branches(
        self,
        handler: Injected[SetUserBranchesCommandHandler],
        user_id: int,
        body: UserBranchesRequest,
        caller: AuthenticatedUser = Depends(_manage),
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[UserBranchesResponse]:
        """Replace the user's branches; an empty list gives back all of them.
        The user's tokens carry them (`bids`) from the next login or refresh,
        and `X-Branch-Id` of another branch answers `BRANCH_ACCESS_DENIED`
        (403). A branch that isn't the tenant's: `REFERENCE_NOT_FOUND` (422)."""
        result = handler.handle(
            SetUserBranchesCommand(
                tenant_id=caller.tenant_id,
                user_id=user_id,
                branch_ids=body.branch_ids,
            )
        )
        return DataResponse(data=UserBranchesResponse.model_validate(result), meta=meta)

    def update_profile(
        self,
        handler: Injected[UpdateUserProfileCommandHandler],
        user_id: int,
        body: UpdateUserProfileRequest,
        caller: AuthenticatedUser = Depends(_manage),
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[UserResponse]:
        result = handler.handle(
            UpdateUserProfileCommand(
                tenant_id=caller.tenant_id,
                user_id=user_id,
                full_name=body.full_name,
            )
        )
        return DataResponse(data=UserResponse.model_validate(result), meta=meta)

    def activate(
        self,
        handler: Injected[ActivateUserCommandHandler],
        user_id: int,
        caller: AuthenticatedUser = Depends(_manage),
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[UserResponse]:
        result = handler.handle(
            ActivateUserCommand(tenant_id=caller.tenant_id, user_id=user_id)
        )
        return DataResponse(data=UserResponse.model_validate(result), meta=meta)

    def deactivate(
        self,
        handler: Injected[DeactivateUserCommandHandler],
        user_id: int,
        caller: AuthenticatedUser = Depends(_manage),
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[UserResponse]:
        result = handler.handle(
            DeactivateUserCommand(tenant_id=caller.tenant_id, user_id=user_id)
        )
        return DataResponse(data=UserResponse.model_validate(result), meta=meta)

    def reset_password(
        self,
        handler: Injected[AdminResetPasswordCommandHandler],
        user_id: int,
        body: AdminResetPasswordRequest,
        caller: AuthenticatedUser = Depends(_manage),
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[UserResponse]:
        result = handler.handle(
            AdminResetPasswordCommand(
                tenant_id=caller.tenant_id,
                user_id=user_id,
                new_password=body.new_password,
                reset_by_user_id=caller.id,
            )
        )
        return DataResponse(data=UserResponse.model_validate(result), meta=meta)

    def reset_two_factor(
        self,
        handler: Injected[ResetTwoFactorCommandHandler],
        user_id: int,
        caller: AuthenticatedUser = Depends(_manage),
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[UserResponse]:
        result = handler.handle(
            ResetTwoFactorCommand(
                tenant_id=caller.tenant_id, user_id=user_id, reset_by_user_id=caller.id
            )
        )
        return DataResponse(data=UserResponse.model_validate(result), meta=meta)

    def revoke_sessions(
        self,
        handler: Injected[RevokeUserSessionsCommandHandler],
        user_id: int,
        caller: AuthenticatedUser = Depends(_manage),
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[UserSessionsRevokedResponse]:
        result = handler.handle(
            RevokeUserSessionsCommand(tenant_id=caller.tenant_id, user_id=user_id)
        )
        return DataResponse(
            data=UserSessionsRevokedResponse.model_validate(result), meta=meta
        )
