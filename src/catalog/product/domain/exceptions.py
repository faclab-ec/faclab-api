from src.shared.domain.exceptions import (
    AlreadyExistsError,
    DomainError,
    InvalidValueError,
    RecordInUseError,
    ValidationError,
)
from src.shared.domain.tax import CONSTRUCTION_MATERIAL_TAX_CODE


class CategoryNameAlreadyExistsError(AlreadyExistsError):
    """Another category of the company has the name, whatever its case (QA
    FQA-H-34)"""

    error_code = "CATEGORY_NAME_ALREADY_EXISTS"

    def __init__(self):
        super().__init__("A category with this name already exists")


class CategoryInUseError(RecordInUseError):
    """A category with products isn't deleted (QA FQA-H-35): they would lose it
    without notice. They move to another category first."""

    def __init__(self, product_count: int):
        super().__init__(
            f"The category has {product_count} products: move them to another "
            "category first",
            extra={"product_count": product_count},
        )


class ProductSkuAlreadyExistsError(AlreadyExistsError):
    error_code = "PRODUCT_SKU_ALREADY_EXISTS"

    def __init__(self):
        super().__init__("A product with this SKU already exists")


class ProductBarcodeAlreadyExistsError(AlreadyExistsError):
    error_code = "PRODUCT_BARCODE_ALREADY_EXISTS"

    def __init__(self):
        super().__init__("A product with this barcode already exists")


class ProductPresentationNameAlreadyExistsError(AlreadyExistsError):
    error_code = "PRODUCT_PRESENTATION_ALREADY_EXISTS"

    def __init__(self):
        super().__init__("The product already has a presentation with this name")


class InvalidPresentationFactorError(InvalidValueError):
    """El factor de conversión de una presentación tiene que ser mayor que cero"""

    def __init__(self):
        super().__init__(
            "The conversion factor of a presentation must be greater than zero"
        )


class BasePresentationFixedError(DomainError):
    """La presentación base es la unidad del producto: solo cambia su código de
    barras, y no se desactiva ni se borra"""

    error_code = "BASE_PRESENTATION_FIXED"

    def __init__(self, detail: str = "Only the barcode of a base presentation changes"):
        super().__init__(detail)


class PresentationInactiveError(DomainError):
    error_code = "PRESENTATION_INACTIVE"

    def __init__(self, presentation_id: int | None):
        super().__init__(f"Presentation {presentation_id} is inactive")


class ProductInactiveError(DomainError):
    """An inactive product isn't sold, quoted nor ordered (QA FQA-H-45). It names
    the product: a sale has several lines. `field`, its place in the body."""

    error_code = "PRODUCT_INACTIVE"

    def __init__(self, product_id: int | None, name: str, field: str | None = None):
        extra = {"product_id": product_id, "product_name": name}
        if field is not None:
            extra["field"] = field
        super().__init__(
            f"Product {name} is inactive", f"product_id={product_id}", extra
        )


class UnitOfMeasureRequiredError(ValidationError):
    """Todo producto tiene su unidad base, en la que se lleva el stock (S5.2)"""

    def __init__(self):
        super().__init__("A product needs its unit of measure")


class ConstructionMaterialTaxMismatchError(DomainError):
    error_code = "CONSTRUCTION_MATERIAL_TAX_MISMATCH"

    def __init__(self):
        super().__init__(
            "A construction material must use the tax code "
            f"{CONSTRUCTION_MATERIAL_TAX_CODE.value}"
        )
