"""Bitácora de auditoría de operaciones sensibles (S3.5).

Cada handler del catálogo registra su entrada con `AuditTrail.record` después
de cambiar el recurso. Se guarda con la sesión de la operación, así que se
confirma o se revierte con ella. El actor, el origen, el id de solicitud y la
sucursal salen del contexto, nunca del comando. Los valores son solo los campos
relevantes: nunca contraseñas, tokens ni correos.
"""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from enum import StrEnum
from typing import Any


class AuditAction(StrEnum):
    """Catálogo de acciones auditadas, `<recurso>.<verbo>`. Una acción nueva
    necesita su escenario en tests/integration/postgres/test_audit_log.py"""

    PRODUCT_CREATED = "product.created"
    PRODUCT_UPDATED = "product.updated"
    # Cambió el costo, el precio de venta o el código de IVA
    PRODUCT_PRICE_CHANGED = "product.price_changed"
    PRODUCT_DELETED = "product.deleted"
    # A presentation of the product (S5.2): box, roll; its price and cost too
    PRODUCT_PRESENTATION_CREATED = "product.presentation_created"
    PRODUCT_PRESENTATION_UPDATED = "product.presentation_updated"
    PRODUCT_PRESENTATION_DELETED = "product.presentation_deleted"
    # Price lists (S5.3): the list, its prices (resource the list) and the list
    # a customer buys with
    PRICE_LIST_CREATED = "price_list.created"
    PRICE_LIST_UPDATED = "price_list.updated"
    PRICE_LIST_DELETED = "price_list.deleted"
    PRICE_LIST_ITEM_CREATED = "price_list.item_created"
    PRICE_LIST_ITEM_UPDATED = "price_list.item_updated"
    PRICE_LIST_ITEM_DELETED = "price_list.item_deleted"
    CUSTOMER_PRICE_LIST_CHANGED = "customer.price_list_changed"
    # Solo el movimiento manual: los de un documento los audita el documento
    MOVEMENT_CREATED = "movement.created"
    ADJUSTMENT_CONFIRMED = "adjustment.confirmed"
    ADJUSTMENT_CANCELLED = "adjustment.cancelled"
    TRANSFER_CONFIRMED = "transfer.confirmed"
    TRANSFER_RECEIVED = "transfer.received"
    TRANSFER_CANCELLED = "transfer.cancelled"
    SALE_CANCELLED = "sale.cancelled"
    SALE_PRICE_OVERRIDDEN = "sale.price_overridden"
    SALE_DISCOUNT_APPLIED = "sale.discount_applied"
    # Reenvío a faclab-invoicing (POST /sales/{id}/request-invoice)
    SALE_INVOICE_REQUESTED = "sale.invoice_requested"
    # Conciliación con faclab-invoicing (S4.3)
    INVOICE_DISCREPANCY_REVIEWED = "invoice_discrepancy.reviewed"
    # Nota de crédito pedida a mano (S4.5): la factura de una venta anulada, o
    # volver a pedirla. La de una devolución la audita la devolución
    CREDIT_NOTE_REQUESTED = "credit_note.requested"
    CREDIT_NOTE_REQUESTED_AGAIN = "credit_note.requested_again"
    REFUND_PROCESSED = "refund.processed"
    REFUND_CANCELLED = "refund.cancelled"
    CASH_MOVEMENT_REGISTERED = "cash_movement.registered"
    # A customer's payment on account (S5.5), in a shift's cash or outside it
    CUSTOMER_PAYMENT_RECORDED = "customer_payment.recorded"
    # Purchasing (S5.7): goods back to the supplier (stock out, accounts
    # payable credited) and a payment to a supplier
    SUPPLIER_RETURN_CONFIRMED = "supplier_return.confirmed"
    SUPPLIER_PAYMENT_RECORDED = "supplier_payment.recorded"
    SHIFT_OPENED = "shift.opened"
    SHIFT_CLOSED = "shift.closed"
    USER_CREATED = "user.created"
    USER_ROLE_CHANGED = "user.role_changed"
    USER_BRANCHES_CHANGED = "user.branches_changed"
    USER_RENAMED = "user.renamed"
    USER_ACTIVATED = "user.activated"
    USER_DEACTIVATED = "user.deactivated"
    USER_PASSWORD_RESET = "user.password_reset"
    # An admin closed every session of the user in the tenant (S9.4)
    USER_SESSIONS_REVOKED = "user.sessions_revoked"
    # The user's second factor was removed for a lost phone (S9.5): by an
    # admin of the tenant, or by the platform's CLI in each of their tenants
    USER_TWO_FACTOR_RESET = "user.two_factor_reset"
    BRANCH_CREATED = "branch.created"
    BRANCH_UPDATED = "branch.updated"
    BRANCH_DELETED = "branch.deleted"
    EMISSION_POINT_CREATED = "emission_point.created"
    EMISSION_POINT_UPDATED = "emission_point.updated"
    EMISSION_POINT_DELETED = "emission_point.deleted"
    POS_TERMINAL_CREATED = "pos_terminal.created"
    POS_TERMINAL_UPDATED = "pos_terminal.updated"
    POS_TERMINAL_DELETED = "pos_terminal.deleted"
    # A bulk import confirmed (S5.8); what the worker writes is audited by each
    # command (product.created, adjustment.confirmed...) in the importer's name
    IMPORT_CONFIRMED = "import.confirmed"
    # The export of all the company's data asked for (S8.7); what the ZIP holds
    # is not in the entry
    DATA_EXPORT_REQUESTED = "data_export.requested"
    # Integration clients (S6.2): created (with its first secret), its name,
    # scopes, branches or addresses changed, a secret added (rotation) or
    # revoked, the client revoked. Never the secret nor its hash
    INTEGRATION_CREATED = "integration.created"
    INTEGRATION_UPDATED = "integration.updated"
    INTEGRATION_SECRET_CREATED = "integration.secret_created"
    INTEGRATION_SECRET_REVOKED = "integration.secret_revoked"
    INTEGRATION_REVOKED = "integration.revoked"
    # Webhook endpoints (S6.4): created, its URL, events, description or
    # exclude_own_changes changed, deleted, enabled, disabled (by hand, by the
    # worker after sustained failures, or with its integration client revoked),
    # its secret rotated. The URL without its query, never the secret
    WEBHOOK_ENDPOINT_CREATED = "webhook_endpoint.created"
    WEBHOOK_ENDPOINT_UPDATED = "webhook_endpoint.updated"
    WEBHOOK_ENDPOINT_DELETED = "webhook_endpoint.deleted"
    WEBHOOK_ENDPOINT_ENABLED = "webhook_endpoint.enabled"
    WEBHOOK_ENDPOINT_DISABLED = "webhook_endpoint.disabled"
    WEBHOOK_ENDPOINT_SECRET_ROTATED = "webhook_endpoint.secret_rotated"

    # Platform operations on a company (S8.5): the operator is the actor and
    # the entry is in the company's log, `source` task. The change to the
    # SRI's production environment is audited by faclab-invoicing
    TENANT_PROVISIONED = "tenant.provisioned"
    TENANT_SUSPENDED = "tenant.suspended"
    TENANT_ACTIVATED = "tenant.activated"
    SUBSCRIPTION_CHANGED = "subscription.changed"
    # The termination of a company's contract (S8.7): started (cancelled, grace
    # period), taken back, anonymized after the grace period. The final purge
    # deletes the log itself, so it only leaves a line in the worker's logs
    TENANT_OFFBOARDING_STARTED = "tenant.offboarding_started"
    TENANT_OFFBOARDING_CANCELLED = "tenant.offboarding_cancelled"
    TENANT_ANONYMIZED = "tenant.anonymized"

    @property
    def resource(self) -> str:
        return self.value.split(".", 1)[0]


class AuditTrail(ABC):
    @abstractmethod
    def record(
        self,
        action: AuditAction,
        resource_id: int | None,
        *,
        before: Mapping[str, Any] | None = None,
        after: Mapping[str, Any] | None = None,
        branch_id: int | None = None,
    ) -> None:
        """Guarda una entrada en la transacción en curso. `branch_id` es la
        sucursal del recurso; sin ella, la del contexto (`X-Branch-Id`)."""
        raise NotImplementedError


def snapshot(source: object, *fields: str) -> dict[str, Any]:
    """Los campos de una entidad tal como están ahora"""
    return {name: getattr(source, name) for name in fields}


def changed(
    before: Mapping[str, Any], after: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Los campos de `after` que cambiaron, con su valor anterior y el nuevo"""
    names = [name for name, value in after.items() if before.get(name) != value]
    return {name: before.get(name) for name in names}, {
        name: after[name] for name in names
    }
