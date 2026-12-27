"""Sans-IO execution of loading plans.

Loading logic is written once as generators yielding `RawCall` and receiving
raw responses, sync and async clients only differ in the driver.
"""

from collections.abc import Generator, Mapping
from dataclasses import dataclass
from typing import Protocol, TypeAlias, TypeVar

from descanso.client import AsyncClient, SyncClient

_T = TypeVar("_T")


class RawMethod(Protocol):
    """Client method returning decoded response data without models."""

    def call_sync(
        self,
        client: SyncClient,
        arguments: Mapping[str, object],
    ) -> object:
        raise NotImplementedError

    async def call_async(
        self,
        client: AsyncClient,
        arguments: Mapping[str, object],
    ) -> object:
        raise NotImplementedError


@dataclass(frozen=True)
class RawCall:
    method: RawMethod
    arguments: Mapping[str, object]


Steps: TypeAlias = Generator[RawCall, object, _T]


def run_sync(client: SyncClient, steps: Steps[_T]) -> _T:
    try:
        call = next(steps)
        while True:
            call = steps.send(call.method.call_sync(client, call.arguments))
    except StopIteration as stop:
        return stop.value


async def run_async(client: AsyncClient, steps: Steps[_T]) -> _T:
    try:
        call = next(steps)
        while True:
            response = await call.method.call_async(client, call.arguments)
            call = steps.send(response)
    except StopIteration as stop:
        return stop.value
