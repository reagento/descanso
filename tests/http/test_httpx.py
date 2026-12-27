from http import HTTPStatus
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient, Client, MockTransport, Response

from descanso import JsonRPCBuilder, JsonRPCError, RestBuilder
from descanso.http.httpx import AsyncHttpxClient, HttpxClient
from descanso.request import HttpRequest
from descanso.response import HttpResponse
from descanso.transformers.response import ErrorRaiser, KeepResponse
from .data import req_resp


@pytest_asyncio.fixture
def sync_session():
    with Client() as session:
        yield session


@pytest_asyncio.fixture
async def async_session():
    async with AsyncClient() as session:
        yield session


@pytest_asyncio.fixture
def sync_client(server_addr, sync_session):
    yield HttpxClient(base_url=server_addr, session=sync_session)


@pytest_asyncio.fixture
async def async_client(server_addr, async_session):
    yield AsyncHttpxClient(base_url=server_addr, session=async_session)


@pytest.mark.parametrize(("req", "expected_resp"), req_resp())
def test_sync_httpx(sync_client, req, expected_resp):
    with sync_client.send_request(req) as resp:
        resp.load_body()
        assert resp == expected_resp


def test_sync_request_sent_once_on_entry(sync_client: HttpxClient) -> None:
    request = HttpRequest()
    context = sync_client.send_request(request)
    request.url = "/conflict"
    with context as response:
        assert response.status_code == HTTPStatus.CONFLICT

    with pytest.raises(RuntimeError), context:
        pass


@pytest.mark.parametrize(("req", "expected_resp"), req_resp())
@pytest.mark.asyncio
async def test_async_httpx(async_client, req, expected_resp):
    async with async_client.asend_request(req) as resp:
        await resp.aload_body()
        assert resp == expected_resp


@pytest.mark.asyncio
async def test_async_request_sent_once_on_entry(
    async_client: AsyncHttpxClient,
) -> None:
    request = HttpRequest()
    context = async_client.asend_request(request)
    request.url = "/conflict"
    async with context as response:
        assert response.status_code == HTTPStatus.CONFLICT

    with pytest.raises(RuntimeError):
        async with context:
            pass


def test_rest_httpx(server_addr, sync_session):
    rest = RestBuilder()

    class Client(HttpxClient):
        @rest.get("/json")
        def do_get(self, body: dict) -> dict: ...

    client = Client(server_addr, sync_session)
    resp = client.do_get({"x": 1})
    assert resp == {"y": 2}


@pytest.mark.parametrize("need_body", [False, True])
def test_full_response(*, need_body: bool) -> None:
    class ClientWithHeaders(HttpxClient):
        @RestBuilder().get("/", response_body_pre_load=None)
        def fetch(self) -> HttpResponse:
            raise NotImplementedError

    raw = Response(200, headers={"X-Test": "received"}, content=b"data")
    with Client(transport=MockTransport(lambda _: raw)) as session:
        client = ClientWithHeaders(
            "https://example.test",
            session,
            transformers=[ErrorRaiser(need_body=need_body)],
        )
        response = client.fetch()

    assert response.body == (b"data" if need_body else None)
    assert response.get_raw_header("X-Test") == "received"
    assert str(response.headers["X-Test"]) == "received"


@pytest.mark.parametrize("need_body", [False, True])
def test_keep_response(*, need_body: bool) -> None:
    keep = KeepResponse(need_body=need_body)

    class KeepClient(HttpxClient):
        @RestBuilder().get("/", response_body_pre_load=keep)
        def fetch(self) -> Any: ...

    raw = Response(200, content=b"data")
    with Client(transport=MockTransport(lambda _: raw)) as session:
        response = KeepClient("https://example.test", session).fetch()

    assert response.status_code == HTTPStatus.OK
    assert response.body == (b"data" if need_body else None)


@pytest.mark.asyncio
async def test_rest_httpx_async(server_addr, async_session):
    rest = RestBuilder()

    class Client(AsyncHttpxClient):
        @rest.get("/json")
        def do_get(self, body: dict) -> dict: ...

    client = Client(server_addr, async_session)
    resp = await client.do_get({"x": 1})
    assert resp == {"y": 2}


@pytest.mark.asyncio
async def test_jsonrpc_httpx_async(server_addr, async_session):
    jsonrpc = JsonRPCBuilder(url="jsonrpc")

    class Client(AsyncHttpxClient):
        @jsonrpc("good")
        def do_good(self, body: Any) -> Any: ...

        @jsonrpc("bad")
        def do_bad(self) -> Any: ...

        @jsonrpc("invalid")
        def do_invalid(self) -> Any: ...

    client = Client(server_addr, async_session)
    resp = await client.do_good([42])
    assert resp == 42

    with pytest.raises(JsonRPCError) as e:
        await client.do_bad()
    assert e.value.code == -32000
    assert e.value.message == "My error"

    with pytest.raises(JsonRPCError) as e:
        await client.do_invalid()
    assert e.value.code == -32601
    assert e.value.message == "Method not found"
