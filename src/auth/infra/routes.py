from fastapi import APIRouter, Depends, Request, Response
from wireup import Injected

from src.auth.app.commands.change_password import (
    ChangePasswordCommand,
    ChangePasswordCommandHandler,
)
from src.auth.app.commands.login import LoginCommand, LoginCommandHandler
from src.auth.app.commands.logout import LogoutCommand, LogoutCommandHandler
from src.auth.app.commands.my_sessions import (
    ListMySessionsQuery,
    ListMySessionsQueryHandler,
    RevokeMySessionsCommand,
    RevokeMySessionsCommandHandler,
)
from src.auth.app.commands.refresh_token import (
    RefreshTokenCommand,
    RefreshTokenCommandHandler,
)
from src.auth.app.commands.select_tenant import (
    SelectTenantCommand,
    SelectTenantCommandHandler,
)
from src.auth.app.commands.sessions import OpenedSession
from src.auth.app.queries.get_my_tenants import (
    GetMyTenantsQuery,
    GetMyTenantsQueryHandler,
)
from src.auth.domain.entities import AuthenticatedUser
from src.auth.domain.exceptions import InvalidTokenError
from src.auth.infra.cookies import (
    clear_refresh_cookie,
    read_refresh_cookie,
    set_refresh_cookie,
)
from src.auth.infra.dependencies import get_current_user
from src.auth.infra.metrics import login_attempt
from src.auth.infra.validators import (
    AuthenticatedUserResponse,
    BranchAccessResponse,
    ChangePasswordRequest,
    LoginRequest,
    RevokedSessionsResponse,
    RevokeSessionsRequest,
    SelectTenantRequest,
    SessionResponse,
    TenantAccessResponse,
    TenantResponse,
    TenantSelectionResponse,
    TokenPairResponse,
)
from src.organization.app.queries.branch import (
    GetAccessibleBranchesQuery,
    GetAccessibleBranchesQueryHandler,
)
from src.shared.infra.dependencies import get_meta
from src.shared.infra.validators import (
    RESPONSES_COMMAND,
    RESPONSES_QUERY,
    DataResponse,
    ListResponse,
    Meta,
)
from src.subscriptions.app.queries.subscription import (
    GetSubscriptionStatusQuery,
    GetSubscriptionStatusQueryHandler,
)
from src.subscriptions.infra.validators import SubscriptionStatusResponse


class AuthRouter:
    def __init__(self):
        self.router = APIRouter()
        self._setup_routes()

    def _setup_routes(self):
        self.router.post(
            "/login",
            response_model=DataResponse[TokenPairResponse | TenantSelectionResponse],
            summary="Login with username and password",
            description=(
                "A user with one active tenant gets the access token and the "
                "tenant, and the refresh token in the HttpOnly "
                "`__Secure-faclab_refresh` cookie (`faclab_refresh` without "
                "HTTPS; Path=/api/auth). A user with several gets a "
                "`selectionToken` and the `tenants` to choose from with "
                "`POST /api/auth/select-tenant`. Without an active tenant: "
                "`NO_ACTIVE_TENANT` (403). Too many failures lock the username or "
                "the client IP: `LOGIN_LOCKED` (429)."
            ),
            responses=RESPONSES_COMMAND,
        )(self.login)
        self.router.post(
            "/select-tenant",
            response_model=DataResponse[TokenPairResponse],
            summary="Open a session in one of the user's tenants",
            description=(
                "Send the login's `selectionToken`, or the current access token to "
                "switch tenants (the current session ends), as "
                "`Authorization: Bearer`. Answers like a one-tenant login and sets "
                "the refresh cookie. A tenant the user can't enter: "
                "`TENANT_ACCESS_DENIED` (403)."
            ),
            responses=RESPONSES_COMMAND,
        )(self.select_tenant)
        self.router.post(
            "/refresh",
            response_model=DataResponse[TokenPairResponse],
            summary="Refresh an access token",
            description=(
                "Reads the refresh token from the refresh cookie and rotates "
                "it. An already used refresh token revokes the session: "
                "`TOKEN_REUSED` (401). A session past its maximum age "
                "(`AUTH_SESSION_MAX_AGE_SECONDS`, 12 hours) is not refreshed: "
                "`INVALID_TOKEN` (401), log in again."
            ),
            responses=RESPONSES_COMMAND,
        )(self.refresh)
        self.router.post(
            "/logout",
            status_code=204,
            summary="End the session of the refresh cookie and clear it",
            responses=RESPONSES_COMMAND,
        )(self.logout)
        self.router.get(
            "/me",
            response_model=DataResponse[AuthenticatedUserResponse],
            summary="Get the currently authenticated user",
            responses=RESPONSES_QUERY,
        )(self.me)
        self.router.post(
            "/change-password",
            status_code=204,
            summary="Change the current user's password",
            description=(
                "The new password follows the policy (S9.4): `WEAK_PASSWORD` "
                "(422) with its `reason`. Every other session of the user ends."
            ),
            responses=RESPONSES_COMMAND,
        )(self.change_password)
        self.router.get(
            "/session",
            status_code=204,
            summary="Check that the access token's session is still open",
            description=(
                "204 while it is; `SESSION_ENDED` (401) once it was closed or "
                "reached its maximum age. faclab-invoicing asks it with the "
                "token it received (S9.4)."
            ),
            responses=RESPONSES_QUERY,
        )(self.session)
        self.router.get(
            "/sessions",
            response_model=ListResponse[SessionResponse],
            summary="The current user's active sessions, in every tenant",
            responses=RESPONSES_QUERY,
        )(self.sessions)
        self.router.post(
            "/sessions/revoke-others",
            response_model=DataResponse[RevokedSessionsResponse],
            summary="Close every session of the user but this one",
            description=(
                "Asks for the password again: a wrong one is "
                "`INVALID_CREDENTIALS` (401)."
            ),
            responses=RESPONSES_COMMAND,
        )(self.revoke_other_sessions)
        self.router.post(
            "/sessions/{session_id}/revoke",
            response_model=DataResponse[RevokedSessionsResponse],
            summary="Close one of the user's sessions",
            description=(
                "Asks for the password again (`INVALID_CREDENTIALS`, 401). "
                "Another user's session is `NOT_FOUND`. Closing this request's "
                "own session also clears its refresh cookie, like a logout."
            ),
            responses=RESPONSES_COMMAND,
        )(self.revoke_session)

    def login(
        self,
        handler: Injected[LoginCommandHandler],
        credentials: LoginRequest,
        request: Request,
        response: Response,
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[TokenPairResponse | TenantSelectionResponse]:
        with login_attempt():
            result = handler.handle(
                LoginCommand(
                    username=credentials.username,
                    password=credentials.password,
                    ip_address=_client_ip(request),
                    user_agent=request.headers.get("user-agent"),
                )
            )
        if result.session is not None:
            return DataResponse(data=_session(response, result.session), meta=meta)
        if result.selection is None:
            raise RuntimeError("login returned neither a session nor a selection")
        return DataResponse(
            data=TenantSelectionResponse(
                selection_token=result.selection.token,
                expires_in=result.selection.expires_in,
                tenants=[
                    TenantAccessResponse.model_validate(
                        {**access.tenant.dict(), "role": access.membership.role}
                    )
                    for access in result.tenants
                ],
            ),
            meta=meta,
        )

    def select_tenant(
        self,
        handler: Injected[SelectTenantCommandHandler],
        body: SelectTenantRequest,
        request: Request,
        response: Response,
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[TokenPairResponse]:
        header = request.headers.get("authorization") or ""
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise InvalidTokenError("no token; log in again")
        session = handler.handle(
            SelectTenantCommand(
                tenant_id=body.tenant_id,
                token=token.strip(),
                ip_address=_client_ip(request),
                user_agent=request.headers.get("user-agent"),
            )
        )
        return DataResponse(data=_session(response, session), meta=meta)

    def refresh(
        self,
        handler: Injected[RefreshTokenCommandHandler],
        request: Request,
        response: Response,
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[TokenPairResponse]:
        refresh_token = read_refresh_cookie(request)
        if not refresh_token:
            raise InvalidTokenError("no refresh token; log in again")
        session = handler.handle(RefreshTokenCommand(refresh_token=refresh_token))
        return DataResponse(data=_session(response, session), meta=meta)

    def logout(
        self,
        handler: Injected[LogoutCommandHandler],
        request: Request,
        response: Response,
    ) -> None:
        """Revokes the session so its tokens stop working. Always 204: an
        expired or unknown token leaves nothing to close."""
        refresh_token = read_refresh_cookie(request)
        if refresh_token:
            handler.handle(LogoutCommand(refresh_token=refresh_token))
        clear_refresh_cookie(response)

    def me(
        self,
        handler: Injected[GetMyTenantsQueryHandler],
        branches_handler: Injected[GetAccessibleBranchesQueryHandler],
        subscription_handler: Injected[GetSubscriptionStatusQueryHandler],
        user: AuthenticatedUser = Depends(get_current_user),
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[AuthenticatedUserResponse]:
        tenants = handler.handle(
            GetMyTenantsQuery(tenant_id=user.tenant_id, user_id=user.id)
        )
        branches = branches_handler.handle(
            GetAccessibleBranchesQuery(branch_ids=user.branch_ids)
        )
        subscription = subscription_handler.handle(GetSubscriptionStatusQuery())
        return DataResponse(
            data=AuthenticatedUserResponse(
                id=user.id,
                username=user.username,
                full_name=user.full_name,
                role=int(user.role),
                permissions=sorted(p.value for p in user.permissions),
                must_change_password=user.must_change_password,
                tenant=TenantResponse.model_validate(tenants["tenant"]),
                tenants=[
                    TenantAccessResponse.model_validate(access)
                    for access in tenants["tenants"]
                ],
                branches=[
                    BranchAccessResponse.model_validate(branch) for branch in branches
                ],
                subscription=SubscriptionStatusResponse.model_validate(subscription),
            ),
            meta=meta,
        )

    def change_password(
        self,
        handler: Injected[ChangePasswordCommandHandler],
        body: ChangePasswordRequest,
        user: AuthenticatedUser = Depends(get_current_user),
    ) -> None:
        handler.handle(
            ChangePasswordCommand(
                user_id=user.id,
                current_password=body.current_password,
                new_password=body.new_password,
                keep_session_id=user.session_id,
                tenant_id=user.tenant_id,
            )
        )

    def session(self, _: AuthenticatedUser = Depends(get_current_user)) -> None:
        """`AuthMiddleware` already checked the token's session"""

    def sessions(
        self,
        handler: Injected[ListMySessionsQueryHandler],
        user: AuthenticatedUser = Depends(get_current_user),
        meta: Meta = Depends(get_meta),
    ) -> ListResponse[SessionResponse]:
        sessions = handler.handle(
            ListMySessionsQuery(user_id=user.id, current_session_id=user.session_id)
        )
        return ListResponse(
            data=[SessionResponse.model_validate(session) for session in sessions],
            meta=meta,
        )

    def revoke_other_sessions(
        self,
        handler: Injected[RevokeMySessionsCommandHandler],
        body: RevokeSessionsRequest,
        user: AuthenticatedUser = Depends(get_current_user),
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[RevokedSessionsResponse]:
        result = handler.handle(
            RevokeMySessionsCommand(
                user_id=user.id,
                password=body.password,
                current_session_id=user.session_id,
            )
        )
        return DataResponse(
            data=RevokedSessionsResponse(revoked=result.revoked), meta=meta
        )

    def revoke_session(
        self,
        session_id: int,
        handler: Injected[RevokeMySessionsCommandHandler],
        body: RevokeSessionsRequest,
        response: Response,
        user: AuthenticatedUser = Depends(get_current_user),
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[RevokedSessionsResponse]:
        result = handler.handle(
            RevokeMySessionsCommand(
                user_id=user.id,
                password=body.password,
                session_id=session_id,
                current_session_id=user.session_id,
            )
        )
        if result.current:
            clear_refresh_cookie(response)
        return DataResponse(
            data=RevokedSessionsResponse(revoked=result.revoked), meta=meta
        )


def _client_ip(request: Request) -> str | None:
    """The client's address; behind the proxy, the one it forwarded"""
    return request.client.host if request.client else None


def _session(response: Response, session: OpenedSession) -> TokenPairResponse:
    """Sets the session's refresh cookie and returns the rest of its tokens"""
    set_refresh_cookie(response, session.pair.refresh_token, session.expires_at)
    return TokenPairResponse(
        access_token=session.pair.access_token,
        token_type=session.pair.token_type,
        expires_in=session.pair.expires_in,
        tenant=TenantResponse.model_validate(session.tenant.dict()),
    )
