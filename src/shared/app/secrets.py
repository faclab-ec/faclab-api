"""Secrets kept encrypted with the environment's master key
(SECRET_ENCRYPTION_KEYS): the webhooks' signing secrets (S6.4) and the users'
TOTP seeds (S9.5). Both are needed in clear to sign or to compute a code, so
they can't be kept as a hash like a password. Modules ask through this port,
like they record audit entries through `AuditTrail`."""

from abc import ABC, abstractmethod


class SecretBox(ABC):
    @abstractmethod
    def seal(self, plain: str) -> str: ...

    @abstractmethod
    def open(self, sealed: str) -> str: ...
