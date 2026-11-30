from abc import ABC, abstractmethod


class CommonPasswords(ABC):
    """The common and breached passwords no new password may be (S9.4),
    normalized (`src.auth.domain.passwords.normalize`). A local list: a
    password is never sent anywhere to be checked."""

    @abstractmethod
    def __contains__(self, normalized: object) -> bool: ...
