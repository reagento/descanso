from adaptix import Retort
from dataclass_rest import get
from dataclass_rest.client_protocol import FactoryProtocol
from dataclass_rest.http.requests import RequestsClient, RequestsMethod
from requests import Response

from .api import CONTENT_TYPE_HEADER, ITEM_PATH, Item
from .models import ItemData
from .stubs import StubFactory


class ReadContentType(RequestsMethod):
    def _response_body(self, response: Response) -> str:
        return response.headers[CONTENT_TYPE_HEADER]


class _HeaderClient(RequestsClient):
    method_class = ReadContentType

    @get(ITEM_PATH)
    def get_raw_content_type(self, item_id: int) -> str: ...


class DataclassRestClient(_HeaderClient):
    method_class = RequestsMethod

    def _init_request_body_factory(self) -> FactoryProtocol:
        return StubFactory()

    def _init_request_args_factory(self) -> FactoryProtocol:
        return self.request_body_factory

    @get(ITEM_PATH)
    def get_item_by_id(self, item_id: int) -> Item: ...

    @get(ITEM_PATH)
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

    @get("items")
    def list_items(self, tag: list[str]) -> list[Item]: ...


class DataclassModelClient(DataclassRestClient):
    def _init_response_body_factory(self) -> FactoryProtocol:
        return Retort()

    @get("items")
    def list_item_models(self, tag: list[str]) -> list[ItemData]: ...
