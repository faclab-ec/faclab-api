"""The password policy (S9.4) for unit tests: the real `PasswordPolicy` over a
short list of common passwords and the tenants given, without reading the
list of the image."""

from collections.abc import Iterable
from uuid import UUID

from src.auth.app.services.common_passwords import CommonPasswords
from src.auth.app.services.password_policy import PasswordPolicy
from src.tenancy.domain.entities import Tenant

# A strong password for tests that don't test the policy
STRONG_PASSWORD = "Granos-de-Cafe-2026"


class FakeCommonPasswords(CommonPasswords):
    def __init__(self, passwords: Iterable[str] = ("password", "123456789012")):
        self.passwords = set(passwords)

    def __contains__(self, normalized: object) -> bool:
        return normalized in self.passwords


class FakeTenants:
    def __init__(self, *tenants: Tenant):
        self.tenants = {tenant.id: tenant for tenant in tenants}

    def get(self, tenant_id: UUID) -> Tenant | None:
        return self.tenants.get(tenant_id)


def password_policy(
    *tenants: Tenant, common: Iterable[str] = ("password", "123456789012")
) -> PasswordPolicy:
    return PasswordPolicy(
        FakeCommonPasswords(common),
        FakeTenants(*tenants),  # ty: ignore[invalid-argument-type]
    )
