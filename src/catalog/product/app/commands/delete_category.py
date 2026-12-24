from dataclasses import dataclass

from wireup import injectable

from src.catalog.product.app.repositories import CategoryRepository, ProductRepository
from src.catalog.product.domain.events import CategoryDeleted
from src.catalog.product.domain.exceptions import CategoryInUseError
from src.shared.app.commands import Command, CommandHandler
from src.shared.app.events import EventPublisher


@dataclass
class DeleteCategoryCommand(Command):
    category_id: int


@injectable(lifetime="scoped")
class DeleteCategoryCommandHandler(CommandHandler[DeleteCategoryCommand, None]):
    """A category with products isn't deleted (QA FQA-H-35): 409 RECORD_IN_USE
    with how many there are (`productCount`)"""

    def __init__(
        self,
        repo: CategoryRepository,
        products: ProductRepository,
        event_publisher: EventPublisher,
    ):
        self.repo = repo
        self.products = products
        self.event_publisher = event_publisher

    def _handle(self, command: DeleteCategoryCommand) -> None:
        product_count = self.products.count_by(category_id=command.category_id)
        if product_count:
            raise CategoryInUseError(product_count)
        self.repo.delete(command.category_id)

        self.event_publisher.publish(
            CategoryDeleted(
                aggregate_id=command.category_id,
                category_id=command.category_id,
            )
        )
