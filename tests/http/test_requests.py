from collections.abc import Sequence
from dataclasses import replace
from http import HTTPStatus
from typing import Any

import pytest
import pytest_asyncio
import requests
from requests_mock import Adapter

from descanso import JsonRPCBuilder, JsonRPCError, RestBuilder
from descanso.fields import FieldIn, FieldOut
from descanso.http.requests import RequestsClient, RequestsResponseWrapper
from descanso.method_spec import MethodSpec
from descanso.request import (
    BaseRequestTransformer,
    HttpRequest,
    RequestTransformer,
)
from descanso.transformers.request import Header
from .data import req_resp


@pytest_asyncio.fixture
def client(server_addr):
    session = requests.Session()
    yield RequestsClient(server_addr, session)


@pytest.mark.parametrize(("req", "expected_resp"), req_resp())
def test_requests(client, req, expected_resp):
    with client.send_request(req) as resp:
        resp.load_body()
        assert resp == expected_resp


def test_request_sent_once_on_entry(client: RequestsClient) -> None:
    request = HttpRequest()
    context = client.send_request(request)
    request.url = "/conflict"
    with context as response:
        assert response.status_code == HTTPStatus.CONFLICT

    with pytest.raises(RuntimeError), context:
        pass


def test_rest_requests(server_addr):
    rest = RestBuilder()

    class Client(RequestsClient):
        @rest.get("/json")
        def do_get(self, body: dict) -> dict: ...

    client = Client(server_addr, requests.Session())
    resp = client.do_get({"x": 1})
    assert resp == {"y": 2}


def test_rest_request_with_default_and_keyword_only_arguments() -> None:
    rest = RestBuilder()

    class Client(RequestsClient):
        @rest.get("/items/{item_id}")
        def get_item(
            self,
            item_id: int,
            /,
            locale: str = "en",
            *,
            limit: int,
        ) -> dict[str, int]: ...

    adapter = Adapter()
    adapter.register_uri(
        "GET",
        "https://example.test/items/42?locale=en&limit=2",
        complete_qs=True,
        request_headers={"Accept-Language": "en"},
        json={"id": 42},
    )
    with requests.Session() as session:
        session.mount("https://example.test/", adapter)
        client = Client(
            "https://example.test",
            session,
            transformers=[Header("Accept-Language", "{locale}")],
        )
        assert client.get_item(42, limit=2) == {"id": 42}
        with pytest.raises(TypeError):
            client.get_item(42)


class AddPrefix(BaseRequestTransformer):
    def transform_request(
        self,
        spec: MethodSpec,
        request: HttpRequest,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
        data: dict[str, Any],
    ) -> HttpRequest:
        return replace(request, url=f"v2/{request.url}")


@pytest.mark.parametrize(
    ("method_transformers", "client_transformers"),
    [
        ([AddPrefix()], []),
        ([], [AddPrefix()]),
        ([AddPrefix() | Header("X-Test", "1")], []),
    ],
)
def test_new_request_from_transformer(
    method_transformers: list[RequestTransformer],
    client_transformers: list[RequestTransformer],
) -> None:
    class Client(RequestsClient):
        @RestBuilder().get("users", *method_transformers)
        def get_users(self) -> list[int]: ...

    adapter = Adapter()
    adapter.register_uri("GET", "https://example.test/v2/users", json=[1])
    with requests.Session() as session:
        session.mount("https://example.test/", adapter)
        client = Client(
            "https://example.test",
            session,
            transformers=client_transformers,
        )
        assert client.get_users() == [1]


def test_raw_header_preserves_transport_value() -> None:
    raw_response = requests.Response()
    value = 'text/plain;  charset="utf-8"'
    raw_response.headers["Content-Type"] = value
    response = RequestsResponseWrapper(raw_response)

    assert response.get_raw_header("content-type") == value
    assert response.get_raw_header("Missing") is None
    assert response.get_raw_header("Missing", "fallback") == "fallback"

    (content_type,) = response.headers
    assert content_type.get("charset") == "utf-8"
    assert response.get_raw_header("Content-Type") == value


def test_jsonrpc_requests(server_addr):
    jsonrpc = JsonRPCBuilder(url="jsonrpc")

    class Client(RequestsClient):
        @jsonrpc("good")
        def do_good(self, body: Any) -> Any: ...

        @jsonrpc("bad")
        def do_bad(self) -> Any: ...

        @jsonrpc("invalid")
        def do_invalid(self) -> Any: ...

    client = Client(server_addr, requests.Session())
    resp = client.do_good([42])
    assert resp == 42

    with pytest.raises(JsonRPCError) as e:
        client.do_bad()
    assert e.value.code == -32000
    assert e.value.message == "My error"

    with pytest.raises(JsonRPCError) as e:
        client.do_invalid()
    assert e.value.code == -32601
    assert e.value.message == "Method not found"
