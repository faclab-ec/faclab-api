"""Resultados de facturación que publica faclab-invoicing en el topic `invoices`.

faclab-invoicing publica ahí el resultado de cada factura (desde S4.2 solo
`InvoiceAuthorized` e `InvoiceRejected`; antes, cada transición). Core lo lee
con su propio consumer group y actúa con el resultado del SRI: si autoriza la
factura, la venta pasa a INVOICED; si la rechaza, su factura deja de estar
pendiente (`invoice_status = REJECTED`, con el motivo que envía en `reason`) y
la venta se puede reenviar o cancelar.
La forma del mensaje es el contrato `contracts/events/invoices/v1.schema.json`.

La venta se busca en la empresa del mensaje (header `faclab-tenant-id`, que
faclab-invoicing copia de la factura desde S2.8), que el consumidor fija antes de
llamar al handler. Un mensaje sin empresa no se puede aplicar y se descarta.

Conciliación (S4.3): un resultado aplicado resuelve la discrepancia
`confirmed_without_result` de la venta, y una factura autorizada de una venta
anulada abre `authorized_on_cancelled` (se anula con nota de crédito, S4.5).
"""

from typing import Any

import structlog

from src.invoicing.app.commands.discrepancies import (
    OpenInvoiceDiscrepancyCommand,
    OpenInvoiceDiscrepancyCommandHandler,
    ResolveInvoiceDiscrepancyCommand,
    ResolveInvoiceDiscrepancyCommandHandler,
)
from src.sales.app.commands.invoice_sale import (
    InvoiceSaleCommand,
    InvoiceSaleCommandHandler,
)
from src.sales.app.commands.reject_invoice import (
    RejectSaleInvoiceCommand,
    RejectSaleInvoiceCommandHandler,
)
from src.sales.domain.entities import InvoiceStatus
from src.sales.domain.exceptions import InvalidSaleStatusError
from src.shared.domain.exceptions import NotFoundError
from src.shared.domain.tenant import current_tenant
from src.shared.infra.events.scope import create_sync_scope

logger = structlog.get_logger(__name__)

INVOICES_TOPIC = "invoices"
INVOICE_AUTHORIZED = "InvoiceAuthorized"
INVOICE_REJECTED = "InvoiceRejected"
# Versiones del contrato que este consumidor entiende; sin el campo no se procesa
SUPPORTED_SCHEMA_VERSIONS = (1,)


def handle_invoice_message(message: dict[str, Any]) -> None:
    """Marca la venta como facturada cuando su factura queda autorizada, o su
    factura como rechazada.

    Los errores que reintentar no arregla se registran y el mensaje se da por
    procesado; cualquier otro (p. ej. la base de datos caída) se propaga para
    que el consumidor lo reintente.
    """
    event_type = message.get("type")
    schema_version = message.get("schema_version")
    if schema_version not in SUPPORTED_SCHEMA_VERSIONS:
        # faclab-invoicing publica una versión nueva solo cuando core ya la
        # acepta (contracts/README.md); reintentar no la vuelve legible
        logger.error(
            "invoice_message_unsupported_version",
            event_type=event_type,
            schema_version=schema_version,
        )
        return
    if event_type not in (INVOICE_AUTHORIZED, INVOICE_REJECTED):
        return

    try:
        sale_id = int(message["saleId"])
        invoice_id = str(message["invoiceId"])
    except (KeyError, TypeError, ValueError):
        # Never the whole message: only what identifies it and what is missing
        logger.error(
            "invoice_message_invalid", event_type=event_type, keys=sorted(message)
        )
        return

    if current_tenant() is None:
        # Without the header the sale can't be looked up in any tenant, and a
        # retry won't bring it
        logger.error(
            "invoice_message_without_tenant", sale_id=sale_id, invoice_id=invoice_id
        )
        return

    try:
        with create_sync_scope() as scope:
            if event_type == INVOICE_REJECTED:
                logger.warning(
                    "invoice_rejected", sale_id=sale_id, invoice_id=invoice_id
                )
                reason = message.get("reason")
                sale = scope.get(RejectSaleInvoiceCommandHandler).handle(
                    RejectSaleInvoiceCommand(
                        sale_id=sale_id,
                        invoice_id=invoice_id,
                        reason=reason if isinstance(reason, str) else None,
                    )
                )
            else:
                sale = scope.get(InvoiceSaleCommandHandler).handle(
                    InvoiceSaleCommand(sale_id=sale_id, invoice_id=invoice_id)
                )
            # A repeated rejection after a resend leaves the sale PENDING: it
            # still waits for the new invoice's result
            if sale["invoice_status"] != InvoiceStatus.PENDING:
                scope.get(ResolveInvoiceDiscrepancyCommandHandler).handle(
                    ResolveInvoiceDiscrepancyCommand(sale_id=sale_id)
                )
    except (NotFoundError, InvalidSaleStatusError) as exc:
        # P. ej. la venta se anuló antes de que el SRI autorizara su factura:
        # eso se resuelve con una nota de crédito, no reintentando
        logger.error(
            "invoice_not_applied",
            sale_id=sale_id,
            invoice_id=invoice_id,
            error=exc.message,
        )
        if event_type == INVOICE_AUTHORIZED and isinstance(exc, InvalidSaleStatusError):
            # In its own transaction: the one above was rolled back
            with create_sync_scope() as scope:
                scope.get(OpenInvoiceDiscrepancyCommandHandler).handle(
                    OpenInvoiceDiscrepancyCommand(
                        sale_id=sale_id, invoice_id=invoice_id
                    )
                )
