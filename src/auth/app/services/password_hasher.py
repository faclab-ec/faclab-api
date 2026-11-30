from abc import ABC, abstractmethod


class PasswordHasher(ABC):
    @abstractmethod
    def hash(self, plain: str) -> str: ...

    @abstractmethod
    def verify(self, plain: str, hashed: str) -> bool: ...

    @abstractmethod
    def verify_and_update(self, plain: str, hashed: str) -> tuple[bool, str | None]:
        """Like verify(); when the password is right but its hash uses an
        older scheme, also returns the new hash to store (S9.4)"""

    @abstractmethod
    def verify_dummy(self, plain: str) -> None:
        """Spend the same time as verify() when there is no user to check
        against, so the response time doesn't tell whether a username exists."""
