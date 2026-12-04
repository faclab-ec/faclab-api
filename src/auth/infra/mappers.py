from typing import Any

from wireup import injectable

from src.auth.domain.entities import AuthSession, LoginFailure, User
from src.auth.domain.two_factor import TwoFactor
from src.auth.infra.models import (
    AuthSessionModel,
    LoginFailureModel,
    UserModel,
    UserTwoFactorModel,
)
from src.shared.infra.mappers import Mapper


@injectable(lifetime="singleton")
class UserMapper(Mapper[User, UserModel]):
    __entity__ = User
    __exclude_fields__ = frozenset({"created_at"})


@injectable(lifetime="singleton")
class AuthSessionMapper(Mapper[AuthSession, AuthSessionModel]):
    """`created_at` is written when the session has it (`open_session` sets
    it): its maximum age counts from it (S9.4)"""

    __entity__ = AuthSession

    def to_dict(self, entity: AuthSession) -> dict[str, Any]:
        values = super().to_dict(entity)
        if values.get("created_at") is None:
            values.pop("created_at", None)
        return values


@injectable(lifetime="singleton")
class LoginFailureMapper(Mapper[LoginFailure, LoginFailureModel]):
    __entity__ = LoginFailure


@injectable(lifetime="singleton")
class TwoFactorMapper(Mapper[TwoFactor, UserTwoFactorModel]):
    __entity__ = TwoFactor
    __exclude_fields__ = frozenset({"created_at"})
