from src.shared.app.platform import PlatformOperators


class FakePlatformOperators(PlatformOperators):
    """The platform's operators for unit tests: the user ids given, active
    unless listed in `inactive`"""

    def __init__(self, *user_ids: int, inactive: tuple[int, ...] = ()):
        self.user_ids = set(user_ids) | set(inactive)
        self.inactive = set(inactive)

    def is_operator(self, user_id: int) -> bool:
        return user_id in self.user_ids

    def is_active_operator(self, user_id: int) -> bool:
        return user_id in self.user_ids and user_id not in self.inactive
