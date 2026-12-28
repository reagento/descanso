"""Root calls of resolvers with data returned by a method."""

from types import GenericAlias
from typing import TypeVar

from descanso.orm.core.resolver import AsyncResolver, Resolver
from ..store import Echo

T = TypeVar("T")


def resolve_one(resolver: Resolver, data: object, model: type[T]) -> T:
    result = resolver.call(Echo(data, model))
    assert isinstance(result, model)
    return result


def resolve_all(resolver: Resolver, data: object, model: type[T]) -> list[T]:
    result = resolver.call(Echo(data, GenericAlias(list, (model,))))
    assert isinstance(result, list)
    return result


async def resolve_all_async(
    resolver: AsyncResolver,
    data: object,
    model: type[T],
) -> list[T]:
    result = await resolver.call(Echo(data, GenericAlias(list, (model,))))
    assert isinstance(result, list)
    return result
