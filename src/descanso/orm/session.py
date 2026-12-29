"""Sessions binding mappers to client instances.

A call through a session prepares the response of the method, then the
step creating the result is wrapped with loading of relationships.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from typing import TypeVar

from descanso.middleware import Around
from descanso.orm.core.assemble.identity_map import IdentityMap
from descanso.orm.core.declare.registry import Registry
from descanso.orm.core.fetch.prepared import PreparedMethod, PreparedResponse
from descanso.orm.core.resolver import AsyncResolver, Resolver

Prepared = PreparedResponse[object]

_T = TypeVar("_T")
_ClientT = TypeVar("_ClientT")


def complete(prepared: Prepared) -> object:
    """Step creating the result of the response as the method does it."""
    return prepared.complete()


async def acomplete(prepared: Prepared) -> object:
    """Async step creating the result as the method does it."""
    return prepared.complete()


@dataclass(frozen=True, slots=True)
class RootCall:
    """Call of a client method through a sync session.

    The response is prepared first, then completed by the resolver.
    """

    resolver: Resolver
    method: PreparedMethod

    def __call__(self, *args: object, **kwargs: object) -> object:
        prepared = self.resolver.prepare(self.method, args, kwargs)
        load_relationships = partial(self.resolver.complete, self.method)
        return Around(complete, load_relationships)(prepared)


@dataclass(frozen=True, slots=True)
class AsyncRootCall:
    """Call of a client method through an async session.

    The response is prepared first, then completed by the resolver.
    """

    resolver: AsyncResolver
    method: PreparedMethod

    async def __call__(self, *args: object, **kwargs: object) -> object:
        prepared = await self.resolver.prepare(self.method, args, kwargs)
        load_relationships = partial(self.resolver.complete, self.method)
        return await Around(acomplete, load_relationships)(prepared)


class ClientProxy:
    """Client whose methods load relationships of mapped results.

    Methods supporting prepared responses are called with `root_call`,
    other attributes are taken from the client.
    """

    __slots__ = ("_client", "_root_call")

    def __init__(
        self,
        client: object,
        root_call: Callable[[PreparedMethod], object],
    ) -> None:
        self._client = client
        self._root_call = root_call

    def __getattr__(self, name: str) -> object:
        attribute = getattr(self._client, name)
        if not isinstance(attribute, PreparedMethod):
            return attribute
        return self._root_call(attribute)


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
        root_call = partial(RootCall, self._resolver)
        # the proxy has all methods of the client with the same signatures
        return ClientProxy(client, root_call)  # type: ignore[return-value]

    def get(self, model: type[_T], key: object) -> _T | None:
        """Return the model by primary key or None if it is not found.

        Known models are returned without requests.
        """
        return self._resolver.get(model, key)


class AsyncSession:
    """Loading of related models through async clients.

    It works like `Session`, await calls of client methods and `get()`.
    Methods of sync clients may be used as loaders.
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
        root_call = partial(AsyncRootCall, self._resolver)
        # the proxy has all methods of the client with the same signatures
        return ClientProxy(client, root_call)  # type: ignore[return-value]

    async def get(self, model: type[_T], key: object) -> _T | None:
        """Return the model by primary key or None if it is not found.

        Known models are returned without requests.
        """
        return await self._resolver.get(model, key)
