"""Composition of steps and middleware wrapping single transformers."""

from collections.abc import Awaitable, Callable

import pytest

from descanso import RestBuilder
from descanso.exceptions import IncompatibleMiddlewareError
from descanso.middleware import (
    Around,
    AroundRequest,
    AroundResponse,
    AsyncPipeline,
    Pipeline,
)
from descanso.request import HttpRequest
from descanso.response import HttpResponse
from descanso.transformers.request import Header
from descanso.transformers.response import JsonLoad
from .scripted import ScriptedClient, Server


class Trace:
    """Middleware recording entering and leaving."""

    def __init__(self, name: str, log: list[str]) -> None:
        self.name = name
        self.log = log

    def __call__(self, value: int, call_next: Callable[[int], int]) -> int:
        self.log.append(f"enter {self.name}")
        result = call_next(value)
        self.log.append(f"exit {self.name}")
        return result


def double(value: int) -> int:
    return value * 2


def add_one(value: int) -> int:
    return value + 1


def cached(value: int, call_next: Callable[[int], int]) -> int:
    return 100


def test_nested_order():
    log: list[str] = []
    step = Around(Around(double, Trace("b", log)), Trace("a", log))

    assert step(3) == 6
    assert log == ["enter a", "enter b", "exit b", "exit a"]


def test_middleware_changes_input_and_result():
    def shifted(value: int, call_next: Callable[[int], int]) -> int:
        return call_next(value + 1) * 10

    assert Around(double, shifted)(3) == 80


def test_ready_result_skips_only_wrapped_step():
    pipeline = Pipeline([add_one, Around(double, cached), add_one])

    assert pipeline(1) == 101


def test_middleware_repeats_step():
    calls: list[int] = []

    def counted(value: int) -> int:
        calls.append(value)
        return value

    def twice(value: int, call_next: Callable[[int], int]) -> int:
        call_next(value)
        return call_next(value)

    assert Around(counted, twice)(5) == 5
    assert calls == [5, 5]


@pytest.mark.asyncio
async def test_async_order():
    log: list[str] = []

    async def adouble(value: int) -> int:
        log.append("step")
        return value * 2

    async def outer(
        value: int,
        call_next: Callable[[int], Awaitable[int]],
    ) -> int:
        log.append("enter")
        result = await call_next(value)
        log.append("exit")
        return result

    step = AsyncPipeline([Around(adouble, outer), adouble])

    assert await step(1) == 4
    assert log == ["enter", "step", "exit", "step"]


class Metrics:
    """Middleware of a transformer recording bodies around it."""

    def __init__(self) -> None:
        self.bodies: list[object] = []

    def __call__(
        self,
        response: HttpResponse,
        call_next: Callable[[HttpResponse], HttpResponse],
    ) -> HttpResponse:
        self.bodies.append(response.body)
        result = call_next(response)
        self.bodies.append(result.body)
        return result


def test_wrapped_response_transformer():
    metrics = Metrics()
    measured = AroundResponse(JsonLoad(), metrics)
    rest = RestBuilder(response_body_pre_load=measured)

    class Api(ScriptedClient):
        @rest.get("items")
        def get_items(self) -> list[int]: ...

    api = Api(Server([(200, [1, 2])]))

    assert api.get_items() == [1, 2]
    assert metrics.bodies == [b"[1, 2]", [1, 2]]
    assert api.server.body_reads == 1


def mark(
    request: HttpRequest,
    call_next: Callable[[HttpRequest], HttpRequest],
) -> HttpRequest:
    result = call_next(request)
    result.headers["X-Marked"] = "yes"
    return result


def test_wrapped_request_transformer_keeps_fields():
    rest = RestBuilder()

    class Api(ScriptedClient):
        @rest.get("items", AroundRequest(Header("X-Value", "{value}"), mark))
        def get_items(self, value: str) -> list[int]: ...

    api = Api(Server([(200, [])]))
    api.get_items("v")

    [sent] = api.server.requests
    assert sent.query_params == []
    assert ("X-Value", "v") in sent.headers
    assert ("X-Marked", "yes") in sent.headers


async def async_metrics(
    response: HttpResponse,
    call_next: Callable[[HttpResponse], HttpResponse],
) -> HttpResponse:
    return call_next(response)


def test_wrapped_transformer_rejects_async_middleware():
    with pytest.raises(IncompatibleMiddlewareError):
        AroundResponse(JsonLoad(), async_metrics)
