from typing import Annotated

import httpx
from apiroute import Client, HttpxClientTransport, Query, route

from .api import ITEM_PATH, Item
from .models import ItemModel


class ApiRouteClient(Client):
    def __init__(self, base_url: str, session: httpx.Client) -> None:
        super().__init__(
            base_url=base_url,
            transport=HttpxClientTransport(session),
        )

    @route(f"/{ITEM_PATH}")
    def get_item_by_id(self, item_id: int) -> Item:
        raise NotImplementedError

    @route(f"/{ITEM_PATH}", returns="response")
    def get_response(self, item_id: int) -> httpx.Response:
        raise NotImplementedError

    @route(f"/{ITEM_PATH}")
    def get_item(
        self,
        item_id: int,
        limit: Annotated[int, Query],
        locale: Annotated[str, Query],
        *,
        currency: Annotated[str, Query],
        region: Annotated[str, Query],
        channel: Annotated[str, Query],
        fields: Annotated[str, Query],
        customer_group: Annotated[str, Query],
        warehouse: Annotated[str, Query],
        revision: Annotated[int, Query],
        image_size: Annotated[int, Query],
        fallback_locale: Annotated[str, Query],
        timezone: Annotated[str, Query],
        market: Annotated[str, Query],
        partner: Annotated[str, Query],
        tax_region: Annotated[str, Query],
        price_list: Annotated[str, Query],
        unit: Annotated[str, Query],
        include: Annotated[str, Query],
        exclude: Annotated[str, Query],
        inventory_status: Annotated[str, Query],
        image_format: Annotated[str | None, Query] = None,
        image_quality: Annotated[int | None, Query] = None,
        theme: Annotated[str | None, Query] = None,
        page: Annotated[int | None, Query] = None,
        offset: Annotated[int | None, Query] = None,
        max_variants: Annotated[int | None, Query] = None,
        min_stock: Annotated[int | None, Query] = None,
        min_rating: Annotated[int | None, Query] = None,
        max_reviews: Annotated[int | None, Query] = None,
        schema_version: Annotated[int | None, Query] = None,
    ) -> Item:
        raise NotImplementedError

    @route("/items")
    def list_items(self, tag: Annotated[list[str], Query]) -> list[Item]:
        raise NotImplementedError

    @route("/items")
    def list_item_models(
        self,
        tag: Annotated[list[str], Query],
    ) -> list[ItemModel]:
        raise NotImplementedError
