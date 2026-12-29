"""Reading the response body within one HTTP attempt."""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from functools import partial

import pytest
from adaptix import Retort

from descanso import ClientError, RestBuilder
from descanso.exceptions import IncompatibleMiddlewareError
from descanso.fields import EXTRA_RESPONSE_TYPE, FieldIn, FieldOut
from descanso.method_spec import MethodSpec
from descanso.middleware import DualMiddleware
from descanso.request import HttpRequest
from descanso.response import BaseResponseTransformer, HttpResponse
from descanso.retry import RetryUnavailable
from descanso.transformers.response import ErrorRaiser, KeepResponse
from ..scripted import AsyncScriptedClient, ScriptedClient, Server

rest = RestBuilder()
strict = RestBuilder(error_raiser=ErrorRaiser(need_body=True))
undecoded = RestBuilder(response_body_pre_load=None)


class Api(ScriptedClient):
    @rest.get("items")
    def get_items(self) -> list[int]: ...

    @strict.get("items")
    def get_items_strictly(self) -> list[int]: ...

    @undecoded.get("items", KeepResponse(need_body=True))
    def get_response(self) -> object: ...


class AsyncApi(AsyncScriptedClient):
    @rest.get("items")
    async def get_items(self) -> list[int]: ...


def test_body_is_read_once():
    api = Api(Server([(200, [1])]))

    assert api.get_items() == [1]
    assert api.server.body_reads == 1


def test_prepare_reads_body_once():
    api = Api(Server([(200, [1])]))

    assert api.get_items.prepare().data == [1]
    assert api.server.body_reads == 1


def test_status_error_without_body():
    api = Api(Server([(404, "missing")]))

    with pytest.raises(ClientError) as error:
        api.get_items()

    assert error.value.body is None
    assert api.server.body_reads == 0


def test_status_error_with_body():
    api = Api(Server([(404, "missing")]))

    with pytest.raises(ClientError) as error:
        api.get_items_strictly()

    assert error.value.body == b'"missing"'
    assert api.server.body_reads == 1


def test_next_transformer_sees_replaced_response():
    api = Api(Server([(200, [1])]))

    response = api.get_response()

    assert isinstance(response, HttpResponse)
    assert response.body == b"[1]"
    assert api.server.body_reads == 1


@pytest.mark.asyncio
async def test_async_body_is_read_once():
    api = AsyncApi(Server([(200, [1])]))

    assert await api.get_items() == [1]
    assert (await api.get_items.prepare_async()).data == [1]
    assert api.server.body_reads == 2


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


def test_client_transformers_after_method_ones():
    recorder = Recorder()
    api = Api(Server([(200, [1])]), [recorder])

    api.get_items()
    api.get_items.prepare()

    assert recorder.bodies == [[1], [1]]


async def async_pass(
    request: HttpRequest,
    call_next: Callable[[HttpRequest], Awaitable[HttpResponse]],
) -> HttpResponse:
    return await call_next(request)


def test_sync_client_rejects_async_middleware():
    builder = RestBuilder(middleware=[async_pass])

    class AsyncMiddlewareApi(ScriptedClient):
        @builder.get("items")
        def get_items(self) -> list[int]: ...

    api = AsyncMiddlewareApi(Server([(200, [1])]))

    with pytest.raises(IncompatibleMiddlewareError):
        api.get_items()

    assert api.server.requests == []


def ask_dicts(
    request: HttpRequest,
    call_next: Callable[[HttpRequest], HttpResponse],
) -> HttpResponse:
    """Middleware replacing the request with one asking for dicts."""
    extras = [*request.extras, (EXTRA_RESPONSE_TYPE, list[dict])]
    return call_next(replace(request, extras=extras))


def test_prepare_uses_sent_request():
    builder = RestBuilder(
        response_body_loader=Retort(),
        middleware=[ask_dicts],
    )

    class ReplacingApi(ScriptedClient):
        @builder.get("items")
        def get_items(self) -> list[int]: ...

    api = ReplacingApi(Server([(200, [{"id": 1}])]))

    assert api.get_items() == [{"id": 1}]
    assert api.get_items.prepare().result_type == list[dict]
    assert api.get_items.prepare().complete() == [{"id": 1}]


def ask_twice(
    request: HttpRequest,
    call_next: Callable[[HttpRequest], HttpResponse],
) -> HttpResponse:
    """Middleware sending two requests and returning the first response."""
    first = call_next(request)
    extras = [*request.extras, (EXTRA_RESPONSE_TYPE, list[int])]
    call_next(replace(request, extras=extras))
    return first


def ask_twice_in_place(
    request: HttpRequest,
    call_next: Callable[[HttpRequest], HttpResponse],
) -> HttpResponse:
    """Middleware changing extras between attempts, the first is returned."""
    first = call_next(request)
    request.extras.append((EXTRA_RESPONSE_TYPE, list[int]))
    call_next(request)
    return first


@pytest.mark.parametrize(
    "middleware",
    [ask_twice, ask_twice_in_place],
    ids=["replaced", "changed in place"],
)
def test_prepare_pairs_response_with_its_request(
    middleware: Callable[..., HttpResponse],
):
    builder = RestBuilder(
        response_body_loader=Retort(),
        middleware=[middleware],
    )

    class TwiceApi(ScriptedClient):
        @builder.get("items")
        def get_items(self) -> list[dict]: ...

    prepared = TwiceApi(Server([(200, [{"id": 1}])])).get_items.prepare()

    assert prepared.result_type == list[dict]
    assert prepared.complete() == [{"id": 1}]


def pass_awaitable(
    request: HttpRequest,
    call_next: Callable[[HttpRequest], Awaitable[HttpResponse]],
) -> Awaitable[HttpResponse]:
    return call_next(request)


@pytest.mark.parametrize(
    "middleware",
    [pass_awaitable, partial(pass_awaitable)],
    ids=["function", "partial"],
)
@pytest.mark.asyncio
async def test_awaitable_middleware_of_async_client(
    middleware: Callable[..., Awaitable[HttpResponse]],
):
    builder = RestBuilder(middleware=[middleware])

    class AsyncMiddlewareApi(AsyncScriptedClient):
        @builder.get("items")
        async def get_items(self) -> list[int]: ...

    assert await AsyncMiddlewareApi(Server([(200, [1])])).get_items() == [1]


@pytest.mark.parametrize(
    "middleware",
    [pass_awaitable, partial(pass_awaitable)],
    ids=["function", "partial"],
)
def test_sync_client_rejects_awaitable_middleware(
    middleware: Callable[..., Awaitable[HttpResponse]],
):
    builder = RestBuilder(middleware=[middleware])

    class SyncApi(ScriptedClient):
        @builder.get("items")
        def get_items(self) -> list[int]: ...

    api = SyncApi(Server([(200, [1])]))

    with pytest.raises(IncompatibleMiddlewareError):
        api.get_items()

    assert api.server.requests == []


class CountRequests:
    """Middleware for sync and async clients counting requests."""

    def __init__(self) -> None:
        self.count = 0

    def __call__(
        self,
        request: HttpRequest,
        call_next: Callable[[HttpRequest], HttpResponse],
    ) -> HttpResponse:
        self.count += 1
        return call_next(request)

    async def call_async(
        self,
        request: HttpRequest,
        call_next: Callable[[HttpRequest], Awaitable[HttpResponse]],
    ) -> HttpResponse:
        self.count += 1
        return await call_next(request)


@pytest.mark.asyncio
async def test_middleware_for_both_clients():
    counter = CountRequests()
    builder = RestBuilder(middleware=[counter])

    class SyncApi(ScriptedClient):
        @builder.get("items")
        def get_items(self) -> list[int]: ...

    class AsyncApi(AsyncScriptedClient):
        @builder.get("items")
        async def get_items(self) -> list[int]: ...

    assert SyncApi(Server([(200, [1])])).get_items() == [1]
    assert await AsyncApi(Server([(200, [2])])).get_items() == [2]
    assert counter.count == 2


class SyncOnly:
    """Middleware with `call_async` which is not async."""

    def __call__(
        self,
        request: HttpRequest,
        call_next: Callable[[HttpRequest], HttpResponse],
    ) -> HttpResponse:
        return call_next(request)

    call_async = __call__


@pytest.mark.asyncio
async def test_async_client_rejects_sync_call_async():
    builder = RestBuilder(middleware=[SyncOnly()])

    class AsyncApi(AsyncScriptedClient):
        @builder.get("items")
        async def get_items(self) -> list[int]: ...

    api = AsyncApi(Server([(200, [1])]))

    with pytest.raises(IncompatibleMiddlewareError):
        await api.get_items()

    assert api.server.requests == []


def test_retry_is_middleware_for_both_clients():
    middleware: DualMiddleware[HttpRequest, HttpResponse] = RetryUnavailable()

    assert isinstance(middleware, DualMiddleware)


class AsyncWithoutDual:
    """Async middleware with an unrelated `call_async` attribute."""

    call_async = False

    async def __call__(
        self,
        request: HttpRequest,
        call_next: Callable[[HttpRequest], Awaitable[HttpResponse]],
    ) -> HttpResponse:
        return await call_next(request)


@pytest.mark.asyncio
async def test_async_middleware_with_call_async_attribute():
    builder = RestBuilder(middleware=[AsyncWithoutDual()])

    class AsyncApi(AsyncScriptedClient):
        @builder.get("items")
        async def get_items(self) -> list[int]: ...

    assert await AsyncApi(Server([(200, [1])])).get_items() == [1]
