"""Root calls of resolvers with data returned by a method."""

from types import GenericAlias
from typing import TypeVar

from descanso.orm import PreparedMethod, PreparedResponse
from descanso.orm.core.resolver import AsyncResolver, Resolver
from ..store import Echo

T = TypeVar("T")


def complete(prepared: PreparedResponse[object]) -> object:
    return prepared.complete()


async def acomplete(prepared: PreparedResponse[object]) -> object:
    return prepared.complete()


def call(resolver: Resolver, method: PreparedMethod) -> object:
    """Call the method as a session does it."""
    prepared = resolver.prepare(method, (), {})
    return resolver.complete(method, prepared, complete)


async def call_async(
    resolver: AsyncResolver,
    method: PreparedMethod,
) -> object:
    """Call the method as an async session does it."""
    prepared = await resolver.prepare(method, (), {})
    return await resolver.complete(method, prepared, acomplete)


def resolve_one(resolver: Resolver, data: object, model: type[T]) -> T:
    result = call(resolver, Echo(data, model))
    assert isinstance(result, model)
    return result


def resolve_all(resolver: Resolver, data: object, model: type[T]) -> list[T]:
    result = call(resolver, Echo(data, GenericAlias(list, (model,))))
    assert isinstance(result, list)
    return result


async def resolve_all_async(
    resolver: AsyncResolver,
    data: object,
    model: type[T],
) -> list[T]:
    method = Echo(data, GenericAlias(list, (model,)))
    result = await call_async(resolver, method)
    assert isinstance(result, list)
    return result
