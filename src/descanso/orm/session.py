"""Sessions binding mappers to client instances."""

from collections.abc import Mapping
from functools import partial
from typing import TypeVar

from descanso.orm.core.assemble.identity_map import IdentityMap
from descanso.orm.core.declare.registry import Registry
from descanso.orm.core.resolver import AsyncResolver, Resolver

_T = TypeVar("_T")
_ClientT = TypeVar("_ClientT")


class ClientProxy:
    """Client whose methods load relationships of mapped results.

    Methods returning a mapped model or a list of them are called through
    the session resolver, other attributes are taken from the client.
    """

    __slots__ = ("_client", "_resolver")

    def __init__(
        self,
        client: object,
        resolver: Resolver | AsyncResolver,
    ) -> None:
        self._client = client
        self._resolver = resolver

    def __getattr__(self, name: str) -> object:
        attribute = getattr(self._client, name)
        if not self._resolver.completes(attribute):
            return attribute
        return partial(self._resolver.call, attribute)


def client_proxy(
    resolver: Resolver | AsyncResolver,
    cls: type[_ClientT],
) -> _ClientT:
    """Return the proxy of the client typed as the client."""
    # the proxy has all methods of the client with the same signatures
    return ClientProxy(  # type: ignore[return-value]
        resolver.client(cls),
        resolver,
    )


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
        return client_proxy(self._resolver, cls)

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
        return client_proxy(self._resolver, cls)

    async def get(self, model: type[_T], key: object) -> _T | None:
        """Return the model by primary key or None if it is not found.

        Known models are returned without requests.
        """
        return await self._resolver.get(model, key)
