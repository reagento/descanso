from pydantic_client import RequestsWebClient, get

from .api import ITEM_PATH, Item
from .models import ItemModel


class PydanticClient(RequestsWebClient):
    @get(ITEM_PATH)
    def get_item_by_id(self, item_id: int) -> Item: ...

    @get(ITEM_PATH, unknown_args_behavior="query")
    def get_item(
        self,
        item_id: int,
        limit: int,
        locale: str,
        *,
        currency: str,
        region: str,
        channel: str,
        fields: str,
        customer_group: str,
        warehouse: str,
        revision: int,
        image_size: int,
        fallback_locale: str,
        timezone: str,
        market: str,
        partner: str,
        tax_region: str,
        price_list: str,
        unit: str,
        include: str,
        exclude: str,
        inventory_status: str,
        image_format: str | None = None,
        image_quality: int | None = None,
        theme: str | None = None,
        page: int | None = None,
        offset: int | None = None,
        max_variants: int | None = None,
        min_stock: int | None = None,
        min_rating: int | None = None,
        max_reviews: int | None = None,
        schema_version: int | None = None,
    ) -> Item: ...

    # pydantic-client rejects nested generic annotations such as list[Item].
    @get("items", unknown_args_behavior="query")
    def list_items(self, tag: list[str]) -> list[dict]: ...

    @get("items", unknown_args_behavior="query")
    def list_item_models(self, tag: list[str]) -> list[ItemModel]: ...
