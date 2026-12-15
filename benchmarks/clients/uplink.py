from requests import Response
from uplink import Consumer, Path, Query, get, response_handler, returns

from .api import ITEM_PATH, Item
from .models import ItemModel


@response_handler
def check_status(response: Response) -> Response:
    response.raise_for_status()
    return response


@check_status
class UplinkClient(Consumer):
    # Quoted return annotations keep Uplink from rebuilding JSON collections.
    @returns.json
    @get(ITEM_PATH)
    def get_item_by_id(self, item_id: Path) -> "Item":
        raise NotImplementedError

    @get(ITEM_PATH)
    def get_response(self, item_id: Path) -> Response:
        raise NotImplementedError

    @returns.json
    @get(ITEM_PATH)
    def get_item(
        self,
        item_id: Path,
        limit: Query,
        locale: Query,
        *,
        currency: Query,
        region: Query,
        channel: Query,
        fields: Query,
        customer_group: Query,
        warehouse: Query,
        revision: Query,
        image_size: Query,
        fallback_locale: Query,
        timezone: Query,
        market: Query,
        partner: Query,
        tax_region: Query,
        price_list: Query,
        unit: Query,
        include: Query,
        exclude: Query,
        inventory_status: Query,
        image_format: Query = None,
        image_quality: Query = None,
        theme: Query = None,
        page: Query = None,
        offset: Query = None,
        max_variants: Query = None,
        min_stock: Query = None,
        min_rating: Query = None,
        max_reviews: Query = None,
        schema_version: Query = None,
    ) -> "Item":
        raise NotImplementedError

    @returns.json
    @get("items")
    def list_items(self, tag: Query) -> "list[Item]":
        raise NotImplementedError

    @returns.json
    @get("items")
    def list_item_models(self, tag: Query) -> list[ItemModel]:
        raise NotImplementedError
