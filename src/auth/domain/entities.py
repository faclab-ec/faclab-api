from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import IntEnum
from uuid import UUID

from src.auth.domain.identity import normalize_identifier
from src.shared.domain.entities import Entity
from src.shared.domain.exceptions import InvalidValueError


class Role(IntEnum):
    ADMIN = 1
    MANAGER = 2
    OPERATOR = 3
    VIEWER = 4
    CASHIER = 5


@dataclass
class User(Entity):
    """Identidad global: el usuario y el email son únicos en la plataforma, sin
    distinguir mayúsculas (`normalize_identifier`). El rol vive en cada
    membresía (`src/tenancy`); `is_active` bloquea la cuenta en todas las
    empresas."""

    username: str
    email: str
    password_hash: str
    id: int | None = None
    is_active: bool = True
    must_change_password: bool = False
    last_login_at: datetime | None = None
    created_at: datetime | None = None
    full_name: str | None = None

    def __post_init__(self) -> None:
        self.username = normalize_identifier(self.username)
        self.email = normalize_identifier(self.email)
        if not self.username:
            raise InvalidValueError("username is required")

    @property
    def display_name(self) -> str:
        """Nombre que se guarda como autor en los documentos"""
        return self.full_name or self.username

    def activate(self) -> None:
        self.is_active = True

    def deactivate(self) -> None:
        self.is_active = False

    def change_password(self, password_hash: str) -> None:
        """El usuario fijó su propia contraseña"""
        self.password_hash = password_hash
        self.must_change_password = False

    def reset_password(self, password_hash: str) -> None:
        """Un admin asignó una contraseña temporal que el usuario debe cambiar"""
        self.password_hash = password_hash
        self.must_change_password = True

    def record_login(self, at: datetime) -> None:
        self.last_login_at = at

    def rename(self, full_name: str | None) -> None:
        self.full_name = (full_name or "").strip() or None


@dataclass
class AuthSession(Entity):
    """Sesión abierta con un login.

    Pertenece a una empresa (`tenant_id`): sus tokens llevan esa empresa
    (`tid`) y su id (`sid`). El refresh y los access tokens (S9.4) solo
    sirven mientras la sesión esté activa, así que revocarla (logout, cambio
    de contraseña, de rol o de sucursales, desactivar al usuario) la cierra
    en segundos aunque sus tokens no hayan vencido. Cada refresh extiende su
    vencimiento, nunca más allá de su vida máxima (`SessionPolicy`).

    El refresh token rota: solo el que lleva `refresh_jti` es válido. El
    inmediatamente anterior se acepta durante una gracia corta después de
    rotar (dos pestañas que refrescan a la vez); cualquier otro ya usado
    indica robo y revoca la sesión.
    """

    user_id: int
    expires_at: datetime
    tenant_id: UUID
    id: int | None = None
    revoked_at: datetime | None = None
    created_at: datetime | None = None
    refresh_jti: str | None = None
    previous_refresh_jti: str | None = None
    refreshed_at: datetime | None = None
    # Desde dónde se abrió, para que el usuario reconozca sus sesiones (S9.4)
    user_agent: str | None = None
    ip_address: str | None = None

    def is_active(self, now: datetime, max_age: timedelta | None = None) -> bool:
        """Sin revocar, sin vencer y, con `max_age`, dentro de su vida máxima
        contada desde que se abrió"""
        if self.revoked_at is not None or self.expires_at <= now:
            return False
        return (
            max_age is None
            or self.created_at is None
            or (self.created_at + max_age > now)
        )

    def revoke(self, now: datetime) -> None:
        if self.revoked_at is None:
            self.revoked_at = now

    def extend(self, until: datetime) -> None:
        self.expires_at = until

    def rotate(self, new_jti: str, now: datetime) -> None:
        self.previous_refresh_jti = self.refresh_jti
        self.refresh_jti = new_jti
        self.refreshed_at = now

    def accepts_previous(self, jti: str, now: datetime, grace: timedelta) -> bool:
        """El token recién reemplazado, presentado dentro de la gracia"""
        return (
            self.previous_refresh_jti is not None
            and jti == self.previous_refresh_jti
            and self.refreshed_at is not None
            and now - self.refreshed_at <= grace
        )


@dataclass(frozen=True)
class SessionPolicy:
    """Cuánto vive una sesión y cuántas puede tener abiertas un usuario
    (S9.4, docs/auth-spec.md).

    `refresh_ttl` es la inactividad: sin un refresh en ese tiempo la sesión
    vence. `max_age` es su vida absoluta desde el login: ningún refresh la
    extiende más allá. Un usuario tiene a lo sumo `max_per_user` sesiones
    activas en cada empresa; abrir otra cierra la más antigua."""

    refresh_ttl: timedelta = timedelta(days=7)
    max_age: timedelta = timedelta(hours=12)
    max_per_user: int = 10

    def expiry(self, created_at: datetime, now: datetime) -> datetime:
        """Hasta cuándo vale la sesión si se usa ahora"""
        return min(now + self.refresh_ttl, created_at + self.max_age)

    def is_active(self, session: AuthSession, now: datetime) -> bool:
        return session.is_active(now, self.max_age)


@dataclass
class LoginFailure(Entity):
    """Un intento de login fallido, contado para el bloqueo"""

    username: str
    attempted_at: datetime
    ip_address: str | None = None
    id: int | None = None

    def __post_init__(self) -> None:
        # Changing the case doesn't give more attempts
        self.username = normalize_identifier(self.username)


@dataclass(frozen=True)
class LoginLockoutPolicy:
    """`max_failures` fallas dentro de `window` bloquean el usuario (o la IP)
    durante `lockout`, contado desde la última falla."""

    max_failures_per_user: int = 5
    max_failures_per_ip: int = 20
    window: timedelta = timedelta(minutes=15)
    lockout: timedelta = timedelta(minutes=15)

    @property
    def retention(self) -> timedelta:
        """Hasta cuándo una falla todavía puede influir en un bloqueo"""
        return max(self.window, self.lockout)


@dataclass(frozen=True)
class AuthenticatedUser:
    """Quien hace la solicitud, según su access token: el rol y los permisos
    son los de su membresía en la empresa `tenant_id`."""

    id: int
    username: str
    role: Role
    tenant_id: UUID
    permissions: frozenset = field(default_factory=frozenset)
    must_change_password: bool = False
    session_id: int | None = None
    full_name: str | None = None
    # Sucursales a las que puede entrar (claim `bids`); None son todas
    branch_ids: frozenset[int] | None = None

    @property
    def display_name(self) -> str:
        """Nombre que se guarda como autor de lo que hace este usuario"""
        return self.full_name or self.username

    def can_enter_branch(self, branch_id: int) -> bool:
        return self.branch_ids is None or branch_id in self.branch_ids
