"""Prepared responses of REST and JSON-RPC methods."""

import json
from collections.abc import Sequence
from dataclasses import dataclass

import pytest
from adaptix import Retort
from httpx import AsyncClient, Client, MockTransport, Request, Response

from descanso import JsonRPCBuilder, RestBuilder
from descanso.exceptions import MissingLoaderError
from descanso.fields import EXTRA_RESPONSE_TYPE, FieldIn, FieldOut
from descanso.http.httpx import AsyncHttpxClient, HttpxClient
from descanso.method_spec import MethodSpec
from descanso.request import HttpRequest
from descanso.response import BaseResponseTransformer, HttpResponse
from descanso.transformers.request import Extra


@dataclass
class User:
    id: int
    name: str


def handle(request: Request) -> Response:
    if request.url.path == "/rpc":
        body = json.loads(request.content)
        result = [{"id": 1, "name": "rpc"}]
        return Response(200, json={"id": body["id"], "result": result})
    return Response(
        200,
        json=[{"id": 1, "name": "rest"}],
        headers={"X-User": "header"},
    )


class Recorder(BaseResponseTransformer):
    """Client transformer remembering bodies it gets."""

    def __init__(self) -> None:
        self.bodies: list[object] = []

    def transform_response(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
        data: dict[str, object],
        request: HttpRequest,
        response: HttpResponse,
    ) -> HttpResponse:
        self.bodies.append(response.body)
        return response


class UserFromHeader(BaseResponseTransformer):
    """Transformer creating the body from a header only."""

    def transform_response(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
        data: dict[str, object],
        request: HttpRequest,
        response: HttpResponse,
    ) -> HttpResponse:
        name = response.get_raw_header("X-User")
        response.body = [{"id": 3, "name": name}]
        return response


rest = RestBuilder(response_body_loader=Retort())
headers = RestBuilder(
    response_body_loader=Retort(),
    response_body_pre_load=UserFromHeader(),
)
rpc = JsonRPCBuilder(url="rpc", response_body_loader=Retort())
raw = RestBuilder()


class Api(HttpxClient):
    @rest.get("users")
    def get_users(self) -> list[User]: ...

    @rest.get("users", Extra(EXTRA_RESPONSE_TYPE, lambda: list[dict]))
    def get_dicts(self) -> list[User]: ...

    @rest.get("users")
    def get_response(self) -> HttpResponse: ...

    @raw.get("users")
    def get_raw(self) -> list[User]: ...

    @raw.get("users", Extra(EXTRA_RESPONSE_TYPE, lambda: list[dict]))
    def get_raw_dicts(self) -> list[User]: ...

    @rpc("users.get")
    def get_rpc_users(self) -> list[User]: ...

    @headers.get("users")
    def get_header_users(self) -> list[User]: ...


class AsyncApi(AsyncHttpxClient):
    @rest.get("users")
    async def get_users(self) -> list[User]: ...

    @headers.get("users")
    async def get_header_users(self) -> list[User]: ...


@pytest.fixture
def recorder() -> Recorder:
    return Recorder()


@pytest.fixture
def api(recorder: Recorder) -> Api:
    session = Client(transport=MockTransport(handle))
    return Api("http://test/", session, transformers=[recorder])


def test_call_transforms_models(api: Api, recorder: Recorder):
    assert api.get_users() == [User(1, "rest")]
    assert recorder.bodies == [[User(1, "rest")]]


def test_prepare_transforms_data(api: Api, recorder: Recorder):
    prepared = api.get_users.prepare()

    assert prepared.data == [{"id": 1, "name": "rest"}]
    assert prepared.result_type == list[User]
    assert recorder.bodies == [[{"id": 1, "name": "rest"}]]


def test_complete(api: Api):
    prepared = api.get_users.prepare()

    assert prepared.complete() == [User(1, "rest")]


def test_complete_record(api: Api):
    prepared = api.get_users.prepare()

    record = prepared.complete_record({"id": 2, "name": "other"}, User)

    assert prepared.can_complete_record(User)
    assert record == User(2, "other")


def test_requested_result_type(api: Api):
    prepared = api.get_dicts.prepare()

    assert prepared.result_type == list[dict]
    assert prepared.complete() == [{"id": 1, "name": "rest"}]


def test_requested_result_type_without_loader(api: Api):
    prepared = api.get_raw_dicts.prepare()

    assert prepared.result_type == list[dict]
    assert prepared.complete() == [{"id": 1, "name": "rest"}]


def test_response_result(api: Api):
    prepared = api.get_response.prepare()

    result = prepared.complete()

    assert isinstance(result, HttpResponse)
    assert result.body == [{"id": 1, "name": "rest"}]


def test_record_without_loader(api: Api):
    prepared = api.get_raw.prepare()

    assert not prepared.can_complete_record(User)
    with pytest.raises(MissingLoaderError):
        prepared.complete_record({"id": 1, "name": "raw"}, User)


def test_transformed_data(api: Api):
    prepared = api.get_header_users.prepare()

    assert prepared.data == [{"id": 3, "name": "header"}]


def test_jsonrpc_data(api: Api):
    prepared = api.get_rpc_users.prepare()

    assert prepared.data == [{"id": 1, "name": "rpc"}]
    assert prepared.complete() == [User(1, "rpc")]


@pytest.mark.asyncio
async def test_async_prepare():
    session = AsyncClient(transport=MockTransport(handle))
    api = AsyncApi("http://test/", session)

    prepared = await api.get_users.prepare_async()

    assert prepared.data == [{"id": 1, "name": "rest"}]
    assert prepared.complete() == [User(1, "rest")]


@pytest.mark.asyncio
async def test_async_transformed_data():
    session = AsyncClient(transport=MockTransport(handle))
    api = AsyncApi("http://test/", session)

    prepared = await api.get_header_users.prepare_async()

    assert prepared.data == [{"id": 3, "name": "header"}]
