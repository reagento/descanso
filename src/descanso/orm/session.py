"""Sessions binding mappers to client instances.

A call through a session prepares the response of the method, then the
step creating the result is wrapped with `LoadRelationships` middleware.
"""

from collections.abc import Callable, Mapping
from functools import partial
from typing import TypeVar

from descanso.orm.core.assemble.identity_map import IdentityMap
from descanso.orm.core.declare.registry import Registry
from descanso.orm.core.fetch.prepared import (
    AsyncPreparedMethod,
    PreparedMethod,
    PreparedResponse,
)
from descanso.orm.core.resolver import (
    AsyncLoadRelationships,
    AsyncResolver,
    LoadRelationships,
    Resolver,
)

Prepared = PreparedResponse[object]

_T = TypeVar("_T")
_ClientT = TypeVar("_ClientT")


def complete(prepared: Prepared) -> object:
    """Step creating the result of the response as the method does it."""
    return prepared.complete()


async def acomplete(prepared: Prepared) -> object:
    """Async step creating the result as the method does it."""
    return prepared.complete()


class ClientProxy:
    """Client whose methods are called through a session.

    `wrap` returns what the session uses instead of a callable attribute,
    other attributes are taken from the client as is.
    """

    __slots__ = ("_client", "_wrap")

    def __init__(
        self,
        client: object,
        wrap: Callable[[object], object],
    ) -> None:
        self._client = client
        self._wrap = wrap

    def __getattr__(self, name: str) -> object:
        attribute = getattr(self._client, name)
        if not callable(attribute):
            return attribute
        return self._wrap(attribute)


class Session:
    """Loading of related models through sync clients.

    `registry` is configured mappers, `clients` are client instances keyed
    by classes owning loader methods. Call methods as
    `session[Client].get_articles()` to load relationships of their results.
    Loaded models are reused between calls until `identity_map` is cleared,
    different sessions never share models.
    """

    def __init__(
        self,
        registry: Registry,
        clients: Mapping[type, object],
    ) -> None:
        self.identity_map = IdentityMap()
        self._resolver = Resolver(registry, clients, self.identity_map)

    def __getitem__(self, cls: type[_ClientT]) -> _ClientT:
        client = self._resolver.client(cls)
        # the proxy has all methods of the client with the same signatures
        return ClientProxy(client, self._wrap)  # type: ignore[return-value]

    def get(self, model: type[_T], key: object) -> _T | None:
        """Return the model by primary key or None if it is not found.

        Known models are returned without requests.
        """
        return self._resolver.get(model, key)

    def _wrap(self, attribute: object) -> object:
        method = self._resolver.method(attribute)
        if method is None:
            return attribute
        return partial(self._call, method)

    def _call(
        self,
        method: PreparedMethod,
        /,
        *args: object,
        **kwargs: object,
    ) -> object:
        prepared = self._resolver.prepare(method, args, kwargs)
        return LoadRelationships(self._resolver, method)(prepared, complete)


class AsyncSession:
    """Loading of related models through async clients.

    It works like `Session`, await calls of client methods and `get()`.
    Sync methods created by `many` can be loaders of related models.
    """

    def __init__(
        self,
        registry: Registry,
        clients: Mapping[type, object],
    ) -> None:
        self.identity_map = IdentityMap()
        self._resolver = AsyncResolver(registry, clients, self.identity_map)

    def __getitem__(self, cls: type[_ClientT]) -> _ClientT:
        client = self._resolver.client(cls)
        # the proxy has all methods of the client with the same signatures
        return ClientProxy(client, self._wrap)  # type: ignore[return-value]

    async def get(self, model: type[_T], key: object) -> _T | None:
        """Return the model by primary key or None if it is not found.

        Known models are returned without requests.
        """
        return await self._resolver.get(model, key)

    def _wrap(self, attribute: object) -> object:
        method = self._resolver.method(attribute)
        if method is None:
            return attribute
        return partial(self._call, method)

    async def _call(
        self,
        method: AsyncPreparedMethod,
        /,
        *args: object,
        **kwargs: object,
    ) -> object:
        prepared = await self._resolver.prepare(method, args, kwargs)
        load_relationships = AsyncLoadRelationships(self._resolver, method)
        return await load_relationships(prepared, acomplete)
