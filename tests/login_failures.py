"""`login_failures` in memory, for the unit tests of the logins"""

from datetime import timedelta

from src.auth.app.repositories import LoginFailureRepository
from src.auth.domain.entities import LoginFailure
from src.auth.domain.identity import normalize_identifier


class InMemoryLoginFailures(LoginFailureRepository):
    def __init__(self):
        self.failures: list[LoginFailure] = []

    def _of(self, username, ip_address):
        username = None if username is None else normalize_identifier(username)
        return [
            f
            for f in self.failures
            if (username is not None and f.username == username)
            or (username is None and f.ip_address == ip_address)
        ]

    def add(self, failure):
        self.failures.append(failure)

    def last_failure_at(self, *, username=None, ip_address=None):
        times = [f.attempted_at for f in self._of(username, ip_address)]
        return max(times, default=None)

    def count_since(self, since, *, username=None, ip_address=None):
        return sum(1 for f in self._of(username, ip_address) if f.attempted_at > since)

    def clear_for_username(self, username):
        username = normalize_identifier(username)
        self.failures = [f for f in self.failures if f.username != username]

    def purge_before(self, before):
        self.failures = [f for f in self.failures if f.attempted_at >= before]

    def age(self, by: timedelta):
        for f in self.failures:
            f.attempted_at -= by
