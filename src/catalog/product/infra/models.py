from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.shared.infra.database import Base, TenantScoped
from src.shared.infra.precision import MoneyColumn, QuantityColumn

if TYPE_CHECKING:
    from src.inventory.movement.infra.models import MovementModel
    from src.inventory.stock.infra.models import StockModel


class CategoryModel(TenantScoped, Base):
    __tablename__ = "categories"
    __table_args__ = (
        # Target of the composite foreign key from products
        UniqueConstraint("tenant_id", "id", name="uq_categories_tenant_id_id"),
        # One name per company whatever its case (QA FQA-H-34), as the imports
        # compare it; `Category` keeps it without the spaces around it
        Index(
            "uq_categories_tenant_name",
            "tenant_id",
            func.lower(text("name")),
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(String(128))

    # A category with products isn't deleted (QA FQA-H-35): the command refuses
    # it and the foreign key backs it up, so the ORM leaves the products alone
    # instead of nulling their category (and the tenant_id of the composite key)
    products: Mapped[list["ProductModel"]] = relationship(
        back_populates="category",
        foreign_keys="ProductModel.category_id",
        passive_deletes="all",
    )


class ProductModel(TenantScoped, Base):
    __tablename__ = "products"
    __table_args__ = (
        # One SKU per company whatever its case (QA FQA-H-42); it is kept as
        # written
        Index(
            "uq_products_tenant_sku",
            "tenant_id",
            func.lower(text("sku")),
            unique=True,
        ),
        # Target of the composite foreign keys from items, stock and movements
        UniqueConstraint("tenant_id", "id", name="uq_products_tenant_id_id"),
        # Composite: the category and the unit are of the product's tenant
        ForeignKeyConstraint(
            ["tenant_id", "category_id"],
            ["categories.tenant_id", "categories.id"],
            name="fk_products_category_tenant",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "unit_of_measure_id"],
            ["units_of_measure.tenant_id", "units_of_measure.id"],
            name="fk_products_unit_of_measure_tenant",
        ),
        # The public API syncs by `updatedSince`, ordered by updated_at and id
        Index("ix_products_tenant_updated_at", "tenant_id", "updated_at", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(String(255))
    purchase_price: Mapped[Decimal | None] = mapped_column(MoneyColumn)
    sale_price: Mapped[Decimal | None] = mapped_column(MoneyColumn)
    tax_code: Mapped[str] = mapped_column(String(16), nullable=False, default="VAT_15")
    construction_material_code: Mapped[str | None] = mapped_column(String(16))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_service: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    min_stock: Mapped[Decimal] = mapped_column(
        QuantityColumn, nullable=False, default=0
    )
    max_stock: Mapped[Decimal | None] = mapped_column(QuantityColumn)
    reorder_point: Mapped[Decimal] = mapped_column(
        QuantityColumn, nullable=False, default=0
    )
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )
    # Every change of the product or of its presentations (S6.3): the public
    # API's `updatedSince` reads it
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=datetime.now,
        onupdate=datetime.now,
        # Also for the rows SQL inserts by itself
        server_default=func.now(),
    )

    category_id: Mapped[int | None] = mapped_column(nullable=True, index=True)
    # The base unit, the one stock is kept in: required since S5.2
    unit_of_measure_id: Mapped[int] = mapped_column(nullable=False)
    category: Mapped["CategoryModel | None"] = relationship(
        back_populates="products", foreign_keys=[category_id]
    )
    # Inventory history must survive product deletion: let the database FKs
    # reject deleting a product that has movements or stock (409).
    movements: Mapped[list["MovementModel"]] = relationship(
        back_populates="product", passive_deletes="all"
    )
    stocks: Mapped[list["StockModel"]] = relationship(
        back_populates="product", passive_deletes="all"
    )


class ProductPresentationModel(TenantScoped, Base):
    """A way of selling or buying a product (S5.2): its base unit (factor 1, the
    product's barcode) and others like a box of 100 or a roll of 50 m"""

    __tablename__ = "product_presentations"
    __table_args__ = (
        # One barcode per company, whatever the product
        UniqueConstraint(
            "tenant_id", "barcode", name="uq_product_presentations_tenant_barcode"
        ),
        UniqueConstraint(
            "tenant_id",
            "product_id",
            "name",
            name="uq_product_presentations_tenant_product_name",
        ),
        # Target of the composite foreign keys from sale, refund and purchase lines
        UniqueConstraint(
            "tenant_id", "id", name="uq_product_presentations_tenant_id_id"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "product_id"],
            ["products.tenant_id", "products.id"],
            name="fk_product_presentations_product_tenant",
            ondelete="CASCADE",
        ),
        # One base presentation per product
        Index(
            "uq_product_presentations_tenant_product_base",
            "tenant_id",
            "product_id",
            unique=True,
            postgresql_where=text("is_base"),
            sqlite_where=text("is_base"),
        ),
        CheckConstraint("factor > 0", name="ck_product_presentations_factor_positive"),
        CheckConstraint(
            "NOT is_base OR (factor = 1 AND sale_price IS NULL "
            "AND purchase_price IS NULL AND is_active)",
            name="ck_product_presentations_base",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    product_id: Mapped[int] = mapped_column(nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    factor: Mapped[Decimal] = mapped_column(QuantityColumn, nullable=False, default=1)
    barcode: Mapped[str | None] = mapped_column(String(64))
    sale_price: Mapped[Decimal | None] = mapped_column(MoneyColumn)
    purchase_price: Mapped[Decimal | None] = mapped_column(MoneyColumn)
    is_base: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now
    )
