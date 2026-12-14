from collections.abc import Sequence

from adaptix import Retort

from descanso import RestBuilder
from descanso.fields import FieldIn, FieldOut
from descanso.http.requests import RequestsClient
from descanso.method_spec import MethodSpec
from descanso.request import HttpRequest
from descanso.response import BaseResponseTransformer, HttpResponse
from descanso.transformers.request import Query
from .api import CONTENT_TYPE_HEADER, ITEM_PATH, Item
from .models import ItemData
from .stubs import StubFactory


class ReadContentType(BaseResponseTransformer):
    def __init__(self, *, raw: bool = False) -> None:
        self.raw = raw

    def transform_response(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
        data: dict[str, object],
        request: HttpRequest,
        response: HttpResponse,
    ) -> HttpResponse:
        if self.raw:
            response.body = response.get_raw_header(CONTENT_TYPE_HEADER)
        else:
            response.body = str(response.headers[CONTENT_TYPE_HEADER])
        return response


class DescansoClient(RequestsClient):
    rest = RestBuilder(response_body_loader=StubFactory())

    @rest.get(ITEM_PATH)
    def get_item_by_id(self, item_id: int) -> Item: ...

    @rest.get(ITEM_PATH, response_body_pre_load=ReadContentType())
    def get_parsed_content_type(self, item_id: int) -> str:
        raise NotImplementedError

    @rest.get(ITEM_PATH, response_body_pre_load=ReadContentType(raw=True))
    def get_raw_content_type(self, item_id: int) -> str:
        raise NotImplementedError

    @rest.get(
        ITEM_PATH,
        Query("limit"),
        Query("locale"),
        Query("currency"),
        Query("region"),
        Query("channel"),
    )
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

    @rest.get("items")
    def list_items(self, tag: list[str]) -> list[Item]: ...

    @rest.get("items", response_body_loader=Retort())
    def list_item_models(self, tag: list[str]) -> list[ItemData]: ...

    del rest
