"""POS read-only routes for products, customers and terminals"""

from fastapi import APIRouter, Depends, Query
from wireup import Injected

from src.auth.domain.permissions import Permission
from src.auth.infra.dependencies import require_branch, require_permission
from src.catalog.product.app.queries.get_products import (
    GetAllProductsQuery,
    GetAllProductsQueryHandler,
    GetProductByBarcodeQuery,
    GetProductByBarcodeQueryHandler,
    GetProductByIdQuery,
    GetProductByIdQueryHandler,
    SearchProductsQuery,
    SearchProductsQueryHandler,
)
from src.catalog.product.infra.validators import ProductBarcodeResponse, ProductResponse
from src.customers.app.commands.customer import (
    CreateCustomerCommand,
    CreateCustomerCommandHandler,
)
from src.customers.app.queries.customer import (
    GetAllCustomersQuery,
    GetAllCustomersQueryHandler,
    GetCustomerByIdQuery,
    GetCustomerByIdQueryHandler,
    GetCustomerByTaxIdQuery,
    GetCustomerByTaxIdQueryHandler,
)
from src.customers.infra.validators import CustomerResponse
from src.organization.app.queries.pos_terminal import (
    GetBranchTerminalsQuery,
    GetBranchTerminalsQueryHandler,
)
from src.organization.infra.validators import PosTerminalResponse
from src.pos.infra.validators import QuickCustomerRequest
from src.shared.infra.dependencies import get_meta
from src.shared.infra.validators import (
    RESPONSES_COMMAND,
    RESPONSES_LIST,
    RESPONSES_QUERY,
    DataResponse,
    ListResponse,
    Meta,
)


class POSProductRouter:
    def __init__(self):
        self.router = APIRouter()
        self._setup_routes()

    def _setup_routes(self):
        _read = [Depends(require_permission(Permission.PRODUCT_READ))]

        self.router.get(
            "",
            response_model=ListResponse[ProductResponse],
            summary="List products",
            responses=RESPONSES_LIST,
            dependencies=_read,
        )(self.get_all)
        self.router.get(
            "/search",
            response_model=ListResponse[ProductResponse],
            summary="Search products by SKU, barcode or name",
            responses=RESPONSES_LIST,
            dependencies=_read,
        )(self.search)
        self.router.get(
            "/barcode",
            response_model=DataResponse[ProductBarcodeResponse],
            summary="Find the product and presentation of a barcode",
            responses=RESPONSES_QUERY,
            dependencies=_read,
        )(self.get_by_barcode)
        self.router.get(
            "/{id}",
            response_model=DataResponse[ProductResponse],
            summary="Get product",
            responses=RESPONSES_QUERY,
            dependencies=_read,
        )(self.get_by_id)

    def get_all(
        self,
        handler: Injected[GetAllProductsQueryHandler],
        meta: Meta = Depends(get_meta),
    ) -> ListResponse[ProductResponse]:
        """List all active products available for POS sale."""
        result = handler.handle(GetAllProductsQuery(is_active=True))
        return ListResponse(
            data=[ProductResponse.model_validate(p) for p in result["items"]], meta=meta
        )

    def search(
        self,
        handler: Injected[SearchProductsQueryHandler],
        term: str = Query(..., description="Search term (SKU, barcode or name)"),
        limit: int = Query(20, ge=1, le=100),
        meta: Meta = Depends(get_meta),
    ) -> ListResponse[ProductResponse]:
        """Search active products by SKU, barcode, or name fragment. Returns up to
        `limit` matches."""
        result = handler.handle(SearchProductsQuery(search_term=term, limit=limit))
        return ListResponse(
            data=[ProductResponse.model_validate(p) for p in result], meta=meta
        )

    def get_by_barcode(
        self,
        handler: Injected[GetProductByBarcodeQueryHandler],
        code: str = Query(
            ..., min_length=1, max_length=64, description="Scanned barcode"
        ),
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[ProductBarcodeResponse]:
        """The active product and the active presentation a scanned barcode
        belongs to: the box of 100 when the box is scanned, with its price
        (`presentation.effectiveSalePrice`). 404 when no presentation has it."""
        result = handler.handle(GetProductByBarcodeQuery(barcode=code))
        return DataResponse(
            data=ProductBarcodeResponse.model_validate(result), meta=meta
        )

    def get_by_id(
        self,
        id: int,
        handler: Injected[GetProductByIdQueryHandler],
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[ProductResponse]:
        """Retrieve a product by its ID, including pricing and tax information."""
        result = handler.handle(GetProductByIdQuery(product_id=id))
        return DataResponse(data=ProductResponse.model_validate(result), meta=meta)


class POSCustomerRouter:
    def __init__(self):
        self.router = APIRouter()
        self._setup_routes()

    def _setup_routes(self):
        _read = [Depends(require_permission(Permission.CUSTOMER_READ))]
        _write = [Depends(require_permission(Permission.CUSTOMER_WRITE))]

        self.router.post(
            "",
            response_model=DataResponse[CustomerResponse],
            summary="Quick create customer",
            status_code=201,
            responses=RESPONSES_COMMAND,
            dependencies=_write,
        )(self.create)
        self.router.get(
            "",
            response_model=ListResponse[CustomerResponse],
            summary="List customers",
            responses=RESPONSES_LIST,
            dependencies=_read,
        )(self.get_all)
        self.router.get(
            "/search/by-tax-id",
            response_model=DataResponse[CustomerResponse],
            summary="Search customer by tax ID",
            responses=RESPONSES_QUERY,
            dependencies=_read,
        )(self.get_by_tax_id)
        self.router.get(
            "/{id}",
            response_model=DataResponse[CustomerResponse],
            summary="Get customer",
            responses=RESPONSES_QUERY,
            dependencies=_read,
        )(self.get_by_id)

    def create(
        self,
        data: QuickCustomerRequest,
        handler: Injected[CreateCustomerCommandHandler],
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[CustomerResponse]:
        """Quickly create a customer with minimal information (name + tax ID) during checkout."""
        command = CreateCustomerCommand(
            name=data.name,
            tax_id=data.tax_id,
            tax_type=data.tax_type,
        )
        result = handler.handle(command)
        return DataResponse(data=CustomerResponse.model_validate(result), meta=meta)

    def get_all(
        self,
        handler: Injected[GetAllCustomersQueryHandler],
        meta: Meta = Depends(get_meta),
    ) -> ListResponse[CustomerResponse]:
        """List all customers for POS lookup."""
        result = handler.handle(GetAllCustomersQuery())
        return ListResponse(
            data=[CustomerResponse.model_validate(c) for c in result["items"]],
            meta=meta,
        )

    def get_by_id(
        self,
        id: int,
        handler: Injected[GetCustomerByIdQueryHandler],
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[CustomerResponse]:
        """Retrieve a customer by their ID."""
        result = handler.handle(GetCustomerByIdQuery(id=id))
        return DataResponse(data=CustomerResponse.model_validate(result), meta=meta)

    def get_by_tax_id(
        self,
        handler: Injected[GetCustomerByTaxIdQueryHandler],
        tax_id: str = Query(..., alias="taxId", description="Tax ID to search for"),
        meta: Meta = Depends(get_meta),
    ) -> DataResponse[CustomerResponse]:
        """Look up a customer by their tax ID (RUC / CI)."""
        result = handler.handle(GetCustomerByTaxIdQuery(tax_id=tax_id))
        return DataResponse(data=CustomerResponse.model_validate(result), meta=meta)


class POSTerminalRouter:
    def __init__(self):
        self.router = APIRouter()
        self._setup_routes()

    def _setup_routes(self):
        self.router.get(
            "",
            response_model=ListResponse[PosTerminalResponse],
            summary="List the branch's terminals",
            responses=RESPONSES_LIST,
            dependencies=[Depends(require_permission(Permission.POS_OPERATE))],
        )(self.get_all)

    def get_all(
        self,
        handler: Injected[GetBranchTerminalsQueryHandler],
        branch_id: int = Depends(require_branch),
        meta: Meta = Depends(get_meta),
    ) -> ListResponse[PosTerminalResponse]:
        """List the active terminals of the branch in `X-Branch-Id`, for the POS
        to choose the one it runs on. Without the header: `BRANCH_REQUIRED`
        (400); a branch that doesn't exist: `NOT_FOUND`; an inactive one:
        `BRANCH_INACTIVE` (409)."""
        result = handler.handle(GetBranchTerminalsQuery(branch_id=branch_id))
        return ListResponse(
            data=[PosTerminalResponse.model_validate(t) for t in result], meta=meta
        )
