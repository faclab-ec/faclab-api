from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session
from wireup import injectable

from src.auth.app.repositories import (
    AuthSessionRepository,
    LoginFailureRepository,
    TwoFactorRepository,
    UserRepository,
)
from src.auth.app.types import TenantMember
from src.auth.domain.entities import AuthSession, LoginFailure, Role, User
from src.auth.domain.exceptions import (
    EmailAlreadyExistsError,
    UsernameAlreadyExistsError,
)
from src.auth.domain.identity import normalize_identifier
from src.auth.domain.two_factor import TwoFactor
from src.auth.infra.mappers import (
    AuthSessionMapper,
    LoginFailureMapper,
    TwoFactorMapper,
    UserMapper,
)
from src.auth.infra.models import (
    AuthSessionModel,
    LoginFailureModel,
    UserModel,
    UserRecoveryCodeModel,
    UserTwoFactorModel,
)
from src.shared.infra.repositories import SqlAlchemyRepository
from src.tenancy.infra.mappers import MembershipMapper
from src.tenancy.infra.models import MembershipModel


@injectable(lifetime="scoped", as_type=UserRepository)
class SqlAlchemyUserRepository(SqlAlchemyRepository[User], UserRepository):
    __model__ = UserModel
    __unique_errors__ = {
        "ix_users_username": UsernameAlreadyExistsError,
        "ix_users_email": EmailAlreadyExistsError,
    }

    def __init__(
        self,
        session: Session,
        mapper: UserMapper,
        membership_mapper: MembershipMapper,
    ):
        super().__init__(session, mapper)
        self.membership_mapper = membership_mapper

    def get_by_username(self, username: str) -> User | None:
        return self.first(username=normalize_identifier(username))

    def get_by_email(self, email: str) -> User | None:
        return self.first(email=normalize_identifier(email))

    def has_two_factor(self, user_id: int) -> bool:
        statement = select(UserTwoFactorModel.id).where(
            UserTwoFactorModel.user_id == user_id,
            UserTwoFactorModel.enabled_at.is_not(None),
        )
        return self.session.execute(statement).first() is not None

    def get_member(self, tenant_id: UUID, user_id: int) -> TenantMember | None:
        statement = _members(tenant_id).where(UserModel.id == user_id)
        row = self.session.execute(statement).first()
        return self._member(row) if row is not None else None

    def paginate_members(
        self,
        tenant_id: UUID,
        *,
        role: Role | None = None,
        is_active: bool | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> dict:
        criteria = []
        if role is not None:
            criteria.append(MembershipModel.role == int(role))
        if is_active is not None:
            criteria.append(MembershipModel.active.is_(is_active))
        statement = _members(tenant_id).where(*criteria).order_by(UserModel.id)
        if limit is not None:
            statement = statement.limit(limit)
        if offset is not None:
            statement = statement.offset(offset)
        total = self.session.scalar(
            select(func.count(MembershipModel.id))
            .where(MembershipModel.tenant_id == tenant_id)
            .where(*criteria)
        )
        return {
            "total": total or 0,
            "limit": limit,
            "offset": offset,
            "items": [
                self._member(row).dict() for row in self.session.execute(statement)
            ],
        }

    def _member(self, row) -> TenantMember:
        user, membership, two_factor_enabled_at = row
        return TenantMember(
            user=self.mapper.to_entity(user),
            membership=self.membership_mapper.to_entity(membership),
            two_factor_enabled=two_factor_enabled_at is not None,
        )


@injectable(lifetime="scoped", as_type=AuthSessionRepository)
class SqlAlchemyAuthSessionRepository(
    SqlAlchemyRepository[AuthSession], AuthSessionRepository
):
    __model__ = AuthSessionModel

    def __init__(self, session: Session, mapper: AuthSessionMapper):
        super().__init__(session, mapper)

    def revoke_all_for_user(
        self,
        user_id: int,
        now: datetime,
        keep_session_id: int | None = None,
        tenant_id: UUID | None = None,
    ) -> int:
        statement = (
            update(AuthSessionModel)
            .where(AuthSessionModel.user_id == user_id)
            .where(AuthSessionModel.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        if keep_session_id is not None:
            statement = statement.where(AuthSessionModel.id != keep_session_id)
        if tenant_id is not None:
            statement = statement.where(AuthSessionModel.tenant_id == tenant_id)
        result = self.session.execute(statement)
        self.session.flush()
        return result.rowcount

    def revoke_all_for_tenant(self, tenant_id: UUID, now: datetime) -> int:
        result = self.session.execute(
            update(AuthSessionModel)
            .where(AuthSessionModel.tenant_id == tenant_id)
            .where(AuthSessionModel.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        self.session.flush()
        return result.rowcount

    def revoke_beyond(
        self, user_id: int, tenant_id: UUID, *, keep: int, now: datetime
    ) -> int:
        newest = (
            select(AuthSessionModel.id)
            .where(*_active_of(user_id, now))
            .where(AuthSessionModel.tenant_id == tenant_id)
            .order_by(AuthSessionModel.created_at.desc(), AuthSessionModel.id.desc())
            .limit(keep)
        )
        result = self.session.execute(
            update(AuthSessionModel)
            .where(*_active_of(user_id, now))
            .where(AuthSessionModel.tenant_id == tenant_id)
            .where(AuthSessionModel.id.not_in(newest.scalar_subquery()))
            .values(revoked_at=now)
            .execution_options(synchronize_session=False)
        )
        self.session.flush()
        return result.rowcount

    def active_for_user(self, user_id: int, now: datetime) -> list[AuthSession]:
        models = self.session.scalars(
            select(AuthSessionModel)
            .where(*_active_of(user_id, now))
            .order_by(AuthSessionModel.created_at.desc(), AuthSessionModel.id.desc())
        )
        return [self.mapper.to_entity(model) for model in models]


def _active_of(user_id: int, now: datetime):
    """The user's sessions not revoked nor expired"""
    return (
        AuthSessionModel.user_id == user_id,
        AuthSessionModel.revoked_at.is_(None),
        AuthSessionModel.expires_at > now,
    )


@injectable(lifetime="scoped", as_type=LoginFailureRepository)
class SqlAlchemyLoginFailureRepository(LoginFailureRepository):
    def __init__(self, session: Session, mapper: LoginFailureMapper):
        self.session = session
        self.mapper = mapper

    def add(self, failure: LoginFailure) -> None:
        self.session.add(LoginFailureModel(**self.mapper.to_dict(failure)))
        self.session.flush()

    def last_failure_at(
        self, *, username: str | None = None, ip_address: str | None = None
    ) -> datetime | None:
        statement = select(func.max(LoginFailureModel.attempted_at))
        return self.session.scalar(_by_key(statement, username, ip_address))

    def count_since(
        self,
        since: datetime,
        *,
        username: str | None = None,
        ip_address: str | None = None,
    ) -> int:
        statement = select(func.count(LoginFailureModel.id)).where(
            LoginFailureModel.attempted_at > since
        )
        return self.session.scalar(_by_key(statement, username, ip_address)) or 0

    def clear_for_username(self, username: str) -> None:
        self.session.execute(
            delete(LoginFailureModel).where(
                LoginFailureModel.username == normalize_identifier(username)
            )
        )
        self.session.flush()

    def purge_before(self, before: datetime) -> None:
        self.session.execute(
            delete(LoginFailureModel).where(LoginFailureModel.attempted_at < before)
        )
        self.session.flush()


@injectable(lifetime="scoped", as_type=TwoFactorRepository)
class SqlAlchemyTwoFactorRepository(TwoFactorRepository):
    """A platform table, like `users`: no tenant filter"""

    def __init__(self, session: Session, mapper: TwoFactorMapper):
        self.session = session
        self.mapper = mapper

    def get(self, user_id: int) -> TwoFactor | None:
        return self.mapper.to_entity(self.session.scalar(_factor_of(user_id)))

    def get_for_update(self, user_id: int) -> TwoFactor | None:
        return self.mapper.to_entity(
            self.session.scalar(_factor_of(user_id).with_for_update())
        )

    def save(self, factor: TwoFactor) -> TwoFactor:
        values = self.mapper.to_dict(factor)
        if factor.id is None:
            # A new enrollment replaces the pending one
            self.session.execute(
                delete(UserTwoFactorModel).where(
                    UserTwoFactorModel.user_id == factor.user_id
                )
            )
            model = UserTwoFactorModel(**values)
            self.session.add(model)
        else:
            model = self.session.get_one(UserTwoFactorModel, factor.id)
            for name, value in values.items():
                setattr(model, name, value)
        self.session.flush()
        return self.mapper.to_entity(model)

    def delete_for_user(self, user_id: int) -> bool:
        self.session.execute(
            delete(UserRecoveryCodeModel).where(
                UserRecoveryCodeModel.user_id == user_id
            )
        )
        result = self.session.execute(
            delete(UserTwoFactorModel).where(UserTwoFactorModel.user_id == user_id)
        )
        self.session.flush()
        return result.rowcount > 0

    def replace_codes(self, user_id: int, code_hashes: list[str]) -> None:
        self.session.execute(
            delete(UserRecoveryCodeModel).where(
                UserRecoveryCodeModel.user_id == user_id
            )
        )
        self.session.add_all(
            UserRecoveryCodeModel(user_id=user_id, code_hash=code_hash)
            for code_hash in code_hashes
        )
        self.session.flush()

    def use_code(self, user_id: int, code_hash: str, at: datetime) -> bool:
        result = self.session.execute(
            update(UserRecoveryCodeModel)
            .where(UserRecoveryCodeModel.user_id == user_id)
            .where(UserRecoveryCodeModel.code_hash == code_hash)
            .where(UserRecoveryCodeModel.used_at.is_(None))
            .values(used_at=at)
        )
        self.session.flush()
        return result.rowcount == 1

    def unused_count(self, user_id: int) -> int:
        return (
            self.session.scalar(
                select(func.count(UserRecoveryCodeModel.id))
                .where(UserRecoveryCodeModel.user_id == user_id)
                .where(UserRecoveryCodeModel.used_at.is_(None))
            )
            or 0
        )


def _factor_of(user_id: int):
    return select(UserTwoFactorModel).where(UserTwoFactorModel.user_id == user_id)


def _members(tenant_id: UUID):
    """Users with a membership in the tenant, each with that membership and
    when their second factor was turned on (S9.5; one row per user at most)"""
    return (
        select(UserModel, MembershipModel, UserTwoFactorModel.enabled_at)
        .join(MembershipModel, MembershipModel.user_id == UserModel.id)
        .outerjoin(UserTwoFactorModel, UserTwoFactorModel.user_id == UserModel.id)
        .where(MembershipModel.tenant_id == tenant_id)
    )


def _by_key(statement, username: str | None, ip_address: str | None):
    """Failures of a username, or of a client IP"""
    if username is not None:
        return statement.where(
            LoginFailureModel.username == normalize_identifier(username)
        )
    if ip_address is not None:
        return statement.where(LoginFailureModel.ip_address == ip_address)
    raise ValueError("username or ip_address is required")
