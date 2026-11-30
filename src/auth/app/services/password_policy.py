from uuid import UUID

from wireup import injectable

from src.auth.app.services.common_passwords import CommonPasswords
from src.auth.domain.passwords import context_words, ensure_strong
from src.tenancy.app.repositories import TenantRepository


@injectable(lifetime="scoped")
class PasswordPolicy:
    """Checks a new password against the policy (S9.4,
    `src/auth/domain/passwords.py`): its length, the common and breached
    passwords, and the words of its context: the user's (username, email,
    name) and the company's (legal and trade name, RUC and the cédula in it).

    Only a password being set is checked: one that already exists keeps
    working until it is changed."""

    def __init__(self, common: CommonPasswords, tenants: TenantRepository):
        self.common = common
        self.tenants = tenants

    def ensure(
        self,
        password: str,
        *,
        tenant_id: UUID | None = None,
        username: str | None = None,
        email: str | None = None,
        full_name: str | None = None,
    ) -> None:
        """Raises `WeakPasswordError` (WEAK_PASSWORD, with its `reason`)"""
        texts = [username, (email or "").split("@")[0], full_name]
        tenant = self.tenants.get(tenant_id) if tenant_id is not None else None
        if tenant is not None:
            texts += [tenant.legal_name, tenant.trade_name, tenant.ruc, tenant.ruc[:10]]
        ensure_strong(password, common=self.common, context=context_words(*texts))
