"""The second factor in the PostgreSQL tests (S9.5): a factor turned on
directly and codes the server hasn't seen yet."""

from datetime import datetime

from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from src.auth.infra.models import UserModel, UserTwoFactorModel
from src.shared.infra.secrets import secret_box
from tests.two_factor import totp_code

# The authenticator app's seed in these tests: 160 bits in base32
SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"


def _user_id(username: str):
    return select(UserModel.id).where(UserModel.username == username).scalar_subquery()


def enroll(engine: Engine, username: str, secret: str = SECRET) -> None:
    """The user's second factor, on, with that seed"""
    with Session(bind=engine) as session:
        user_id = session.scalar(select(_user_id(username)))
        session.add(
            UserTwoFactorModel(
                user_id=user_id,
                secret_ciphertext=secret_box().seal(secret),
                enabled_at=datetime.now(),
            )
        )
        session.commit()


def fresh_code(engine: Engine, username: str, secret: str = SECRET) -> str:
    """A code of the app the server takes: the step used last is forgotten, so
    several logins of a test don't collide in one step (the replay check has
    its own tests)"""
    with Session(bind=engine) as session:
        session.execute(
            update(UserTwoFactorModel)
            .where(UserTwoFactorModel.user_id == _user_id(username))
            .values(last_used_step=None)
        )
        session.commit()
    return totp_code(secret)
