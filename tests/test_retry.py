"""Repeating HTTP attempts answered with 503."""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import replace

import pytest
from kiss_headers import Header as HeaderValue

from descanso import ClientError, RestBuilder, ServerError
from descanso.fields import FieldIn, FieldOut
from descanso.method_spec import MethodSpec
from descanso.request import HttpRequest
from descanso.response import BaseResponseTransformer, HttpResponse
from descanso.retry import (
    AsyncRetryUnavailable,
    NegativeDelayError,
    NonPositiveAttemptsError,
    RetryUnavailable,
)
from descanso.transformers.request import Extra, Header
from descanso.transformers.response import ErrorRaiser
from .scripted import AsyncScriptedClient, ScriptedClient, Server

UNAVAILABLE = (503, "busy")
OK = (200, [1])


def stamp(
    request: HttpRequest,
    call_next: Callable[[HttpRequest], HttpResponse],
) -> HttpResponse:
    """Middleware of an attempt changing the request in place."""
    request.headers["X-Attempt"] = "1"
    if "X-Trace" in request.headers:
        trace = request.headers["X-Trace"]
        assert isinstance(trace, HeaderValue)
        trace.insert(0, attempt="1")
    request.query_params.append(("attempt", "1"))
    for _, value in [*request.query_params, *request.extras]:
        if isinstance(value, list):
            value.append("changed")
    return call_next(request)


def rewrite_to_post(
    request: HttpRequest,
    call_next: Callable[[HttpRequest], HttpResponse],
) -> HttpResponse:
    return call_next(replace(request, method="POST"))


def post_temporarily(
    request: HttpRequest,
    call_next: Callable[[HttpRequest], HttpResponse],
) -> HttpResponse:
    """Middleware sending POST and restoring the method afterwards."""
    request.method = "POST"
    try:
        return call_next(request)
    finally:
        request.method = "GET"


class FailingTransformer(BaseResponseTransformer):
    """Transformer raising ServerError by itself."""

    def transform_response(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
        data: dict[str, object],
        request: HttpRequest,
        response: HttpResponse,
    ) -> HttpResponse:
        raise ServerError(503, "from transformer", None)


retry = RestBuilder(exchange_middleware=[RetryUnavailable(2), stamp])
allowing = retry.with_params(error_raiser=ErrorRaiser(except_codes=[503]))


def post_in_place(
    request: HttpRequest,
    call_next: Callable[[HttpRequest], HttpResponse],
) -> HttpResponse:
    request.method = "POST"
    return call_next(request)


class RestoreGet(BaseResponseTransformer):
    """Transformer turning the sent request back into GET."""

    def transform_response(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
        data: dict[str, object],
        request: HttpRequest,
        response: HttpResponse,
    ) -> HttpResponse:
        request.method = "GET"
        return response


class NestedCall(BaseResponseTransformer):
    """Transformer calling another method which is rejected with 503."""

    def transform_response(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
        data: dict[str, object],
        request: HttpRequest,
        response: HttpResponse,
    ) -> HttpResponse:
        nested = ScriptedClient(Server([UNAVAILABLE]))
        Api.get_items_once.__get__(nested)()
        return response


class Api(ScriptedClient):
    @retry.get("items")
    def get_items(self, page: int = 1) -> list[int]: ...

    @retry.get(
        "items",
        Header("X-Trace", "base"),
        Extra("labels", lambda: ["label"]),
        query_param_post_dump=None,
    )
    def get_tagged(self, tag: list[str]) -> list[int]: ...

    @RestBuilder(
        exchange_middleware=[RetryUnavailable(2), rewrite_to_post],
    ).get("items")
    def get_rewritten(self) -> list[int]: ...

    @RestBuilder(
        exchange_middleware=[RetryUnavailable(2), post_temporarily],
    ).get("items")
    def get_posted(self) -> list[int]: ...

    @RestBuilder(
        exchange_middleware=[RetryUnavailable(2), post_in_place],
    ).get("items", RestoreGet())
    def get_restored(self) -> list[int]: ...

    @retry.get("items", NestedCall())
    def get_with_nested_call(self) -> list[int]: ...

    @retry.post("items")
    def create_item(self, body: int) -> list[int]: ...

    @RestBuilder().get("items")
    def get_items_once(self) -> list[int]: ...

    @retry.get("items", FailingTransformer())
    def get_failing(self) -> list[int]: ...

    @allowing.get("items")
    def get_allowed(self) -> object: ...


class AsyncApi(AsyncScriptedClient):
    @RestBuilder(exchange_middleware=[AsyncRetryUnavailable(2)]).get("items")
    async def get_items(self) -> list[int]: ...


def test_unavailable_then_ok():
    api = Api(Server([UNAVAILABLE, OK]))

    assert api.get_items(page=2) == [1]

    first, second = api.server.requests
    assert first == second
    assert second.query_params == [("page", "2"), ("attempt", "1")]
    assert second.headers.count(("X-Attempt", "1")) == 1


def test_attempts_are_isolated():
    api = Api(Server([UNAVAILABLE, OK]))

    api.get_tagged(tag=["a"])

    first, second = api.server.requests
    assert first == second
    assert ("tag", ["a", "changed"]) in second.query_params
    assert ("labels", ["label", "changed"]) in second.extras


def test_last_error_is_raised():
    api = Api(Server([UNAVAILABLE, (503, "still busy")]))

    with pytest.raises(ServerError) as error:
        api.get_items()

    assert error.value.status_code == 503
    assert len(api.server.requests) == 2


@pytest.mark.parametrize(
    ("call", "replies"),
    [
        (lambda api: api.get_items_once(), [UNAVAILABLE, OK]),
        (lambda api: api.create_item(1), [UNAVAILABLE, OK]),
        (lambda api: api.get_items(), [(400, "bad"), OK]),
        (lambda api: api.get_failing(), [OK]),
        (lambda api: api.get_rewritten(), [UNAVAILABLE, OK]),
        (lambda api: api.get_posted(), [UNAVAILABLE, OK]),
        (lambda api: api.get_restored(), [UNAVAILABLE, OK]),
        (lambda api: api.get_with_nested_call(), [OK]),
    ],
    ids=[
        "without retry",
        "post",
        "client error",
        "transformer error",
        "request rewritten to post",
        "post restored to get",
        "post restored by transformer",
        "nested call",
    ],
)
def test_single_request(
    call: Callable[[Api], object],
    replies: list[tuple[int, object]],
):
    api = Api(Server(replies))

    with pytest.raises((ServerError, ClientError)):
        call(api)

    assert len(api.server.requests) == 1


def test_invalid_body_is_not_repeated():
    api = Api(Server([(200, b"{"), OK]))

    with pytest.raises(ValueError, match="Expecting"):
        api.get_items()

    assert len(api.server.requests) == 1


def test_allowed_status_is_kept():
    api = Api(Server([UNAVAILABLE, OK]))

    api.get_allowed()

    assert len(api.server.requests) == 1


def test_attempts_must_be_positive():
    with pytest.raises(NonPositiveAttemptsError):
        RetryUnavailable(0)


@pytest.mark.asyncio
async def test_async_unavailable_then_ok():
    api = AsyncApi(Server([UNAVAILABLE, OK]))

    assert await api.get_items() == [1]
    assert len(api.server.requests) == 2


@pytest.mark.asyncio
async def test_cancelled_call_releases_response():
    server = Server([UNAVAILABLE, OK], stall_on=2)
    task = asyncio.create_task(AsyncApi(server).get_items())
    await server.stalled.wait()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert server.open_responses == 0
    assert len(server.requests) == 2


class Pauses:
    """Records pauses and open responses of the server at their time."""

    def __init__(self, server: Server) -> None:
        self.server = server
        self.taken: list[tuple[float, int]] = []

    def sleep(self, delay: float) -> None:
        self.taken.append((delay, self.server.open_responses))

    async def asleep(self, delay: float) -> None:
        self.sleep(delay)


def get_paused(server: Server, pauses: Pauses) -> list[int]:
    """Call a method repeating up to 3 times with pauses of 0.5 s."""
    retrying = RestBuilder(
        exchange_middleware=[
            RetryUnavailable(3, delay=0.5, sleep=pauses.sleep),
        ],
    )

    class PausedApi(ScriptedClient):
        @retrying.get("items")
        def get_items(self) -> list[int]: ...

    return PausedApi(server).get_items()


@pytest.mark.parametrize(
    ("replies", "taken"),
    [
        ([OK], []),
        ([UNAVAILABLE, UNAVAILABLE, OK], [(0.5, 0), (0.5, 0)]),
    ],
    ids=["first attempt", "third attempt"],
)
def test_pause_between_attempts(
    replies: list[tuple[int, object]],
    taken: list[tuple[float, int]],
):
    server = Server(replies)
    pauses = Pauses(server)

    get_paused(server, pauses)

    assert pauses.taken == taken


def test_no_pause_after_last_attempt():
    server = Server([UNAVAILABLE])
    pauses = Pauses(server)

    with pytest.raises(ServerError):
        get_paused(server, pauses)

    assert len(server.requests) == 3
    assert pauses.taken == [(0.5, 0), (0.5, 0)]


@pytest.mark.asyncio
async def test_async_pause_between_attempts():
    server = Server([UNAVAILABLE, OK])
    pauses = Pauses(server)
    retrying = RestBuilder(
        exchange_middleware=[
            AsyncRetryUnavailable(2, delay=0.5, sleep=pauses.asleep),
        ],
    )

    class PausedApi(AsyncScriptedClient):
        @retrying.get("items")
        async def get_items(self) -> list[int]: ...

    assert await PausedApi(server).get_items() == [1]
    assert pauses.taken == [(0.5, 0)]


def test_delay_must_not_be_negative():
    with pytest.raises(NegativeDelayError):
        RetryUnavailable(delay=-1)
