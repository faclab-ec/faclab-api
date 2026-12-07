"""invoices v1: the examples in contracts/events/invoices/ match the schema that
faclab-invoicing validates its producer against, and core handles each of them."""

from contextlib import contextmanager
from unittest.mock import MagicMock

import pytest

from src.invoicing.infra import invoice_messages
from src.invoicing.infra.invoice_messages import handle_invoice_message
from src.sales.app.commands.invoice_sale import (
    InvoiceSaleCommand,
    InvoiceSaleCommandHandler,
)
from src.sales.app.commands.reject_invoice import (
    RejectSaleInvoiceCommand,
    RejectSaleInvoiceCommandHandler,
)
from tests.contract.contracts import errors, examples, validator

SCHEMA = validator("invoices")
EXAMPLES = examples("invoices")


@pytest.fixture
def command_handler(monkeypatch, in_tenant) -> MagicMock:
    """Runs in the message's tenant, as the consumer sets it from the header.
    The sale's commands share this mock; the reconciliation's get their own"""
    handler = MagicMock()
    sale_handlers = (InvoiceSaleCommandHandler, RejectSaleInvoiceCommandHandler)
    scope = MagicMock()
    scope.get.side_effect = lambda cls: handler if cls in sale_handlers else MagicMock()

    @contextmanager
    def fake_scope(tenant=None):
        yield scope

    monkeypatch.setattr(invoice_messages, "create_sync_scope", fake_scope)
    return handler


def test_the_examples_cover_both_results():
    assert set(EXAMPLES) == {"invoice-authorized", "invoice-rejected"}


@pytest.mark.parametrize("name", sorted(EXAMPLES))
def test_examples_match_the_contract(name):
    assert errors(SCHEMA, EXAMPLES[name]) == []


@pytest.mark.parametrize("name", sorted(EXAMPLES))
def test_core_acts_on_the_sris_answer(command_handler, name):
    """Authorized: the sale is invoiced. Rejected: its invoice stops being
    pending (S3.3)"""
    message = EXAMPLES[name]

    handle_invoice_message(message)

    ids = {"sale_id": int(message["saleId"]), "invoice_id": message["invoiceId"]}
    if message["type"] == "InvoiceAuthorized":
        command_handler.handle.assert_called_once_with(InvoiceSaleCommand(**ids))
    else:
        # With the SRI's reason (S3.4), which the sale shows
        command_handler.handle.assert_called_once_with(
            RejectSaleInvoiceCommand(**ids, reason=message["reason"])
        )


def test_a_rejection_always_says_its_reason():
    """null when the SRI gave none, never omitted"""
    message = dict(EXAMPLES["invoice-rejected"])

    assert errors(SCHEMA, {**message, "reason": None}) == []
    assert errors(SCHEMA, {**message, "reason": 45}) != []
    del message["reason"]
    assert errors(SCHEMA, message) != []


def test_an_authorization_carries_no_reason():
    message = {**EXAMPLES["invoice-authorized"], "reason": None}

    assert errors(SCHEMA, message) != []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("type", "InvoiceSigned"),
        ("status", "signed"),
        ("status", "rejected"),
        ("schema_version", 2),
    ],
    ids=["intermediate-type", "intermediate-status", "status-of-other-type", "v2"],
)
def test_only_the_results_of_v1_match_the_contract(field, value):
    message = {**EXAMPLES["invoice-authorized"], field: value}

    assert errors(SCHEMA, message) != []


def test_a_message_without_version_is_dropped(command_handler):
    message = dict(EXAMPLES["invoice-authorized"])
    del message["schema_version"]

    assert errors(SCHEMA, message) != []
    handle_invoice_message(message)

    command_handler.handle.assert_not_called()
