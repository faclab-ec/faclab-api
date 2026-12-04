"""Segundo factor (S9.5, docs/auth-spec.md): un código TOTP (RFC 6238) después
de la contraseña, con códigos de recuperación de un solo uso.

El factor es del usuario, una identidad global: el mismo en todas sus empresas
y en la consola de plataforma. Se le exige a quien tiene uno de los roles de
`TwoFactorPolicy.required_roles` en alguna empresa activa y a los operadores
de plataforma; cualquiera puede activarlo por su cuenta."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from src.auth.domain.entities import Role
from src.shared.domain.entities import Entity

# Cuántos códigos de recuperación se entregan en cada alta o regeneración
RECOVERY_CODE_COUNT = 10


class TwoFactorStep(StrEnum):
    """Qué falta después de la contraseña"""

    # El usuario ya tiene el factor: escribe el código de su app
    VERIFY = "verify"
    # Se le exige y no lo tiene: lo da de alta antes de entrar
    ENROLL = "enroll"


class TwoFactorContext(StrEnum):
    """Dónde entra el usuario: una empresa o la consola de plataforma. Un token
    intermedio de un lado no sirve en el otro"""

    COMPANY = "company"
    PLATFORM = "platform"


@dataclass
class TwoFactor(Entity):
    """El factor TOTP de un usuario. `secret_ciphertext` es la semilla cifrada
    con la llave maestra (`SecretBox`); mientras `enabled_at` es None el alta
    está pendiente de confirmarse con un código y el factor no se pide.
    `last_used_step` es el paso de 30 s del último código aceptado: ninguno
    igual o anterior vuelve a servir (ASVS 6.5.1)."""

    user_id: int
    secret_ciphertext: str
    id: int | None = None
    enabled_at: datetime | None = None
    last_used_step: int | None = None
    created_at: datetime | None = None

    @property
    def is_enabled(self) -> bool:
        return self.enabled_at is not None

    def accept(self, step: int) -> None:
        """Registra el paso del código que se acaba de aceptar"""
        if self.last_used_step is not None and step <= self.last_used_step:
            raise ValueError("a TOTP step can only be used once")
        self.last_used_step = step

    def enable(self, at: datetime, step: int) -> None:
        """El usuario confirmó el alta con un código de su app"""
        self.accept(step)
        self.enabled_at = at


@dataclass
class RecoveryCode(Entity):
    """Un código de recuperación: solo su hash SHA-256 (tiene 120 bits de
    entropía, ASVS 6.5.2) y si ya se usó"""

    user_id: int
    code_hash: str
    id: int | None = None
    used_at: datetime | None = None
    created_at: datetime | None = None


@dataclass(frozen=True)
class TwoFactorPolicy:
    """A quién se le exige el segundo factor en el login de las empresas.

    `enabled` en false (AUTH_TWO_FACTOR_ENABLED, el interruptor de rollback) no
    pide código a nadie ni exige nada, sin borrar las altas. La consola de
    plataforma no la consulta: siempre lo exige."""

    enabled: bool = True
    required_roles: frozenset[Role] = frozenset({Role.ADMIN})

    def required(self, roles: Iterable[Role], *, operator: bool = False) -> bool:
        """Si un usuario con esos roles (en sus empresas activas) debe tenerlo"""
        if not self.enabled:
            return False
        return operator or any(role in self.required_roles for role in roles)

    def asks(self, factor: TwoFactor | None, required: bool) -> TwoFactorStep | None:
        """Qué pide el login después de la contraseña: el código, el alta o
        nada"""
        if not self.enabled:
            return None
        if factor is not None and factor.is_enabled:
            return TwoFactorStep.VERIFY
        return TwoFactorStep.ENROLL if required else None
