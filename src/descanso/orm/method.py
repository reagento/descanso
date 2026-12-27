from collections.abc import Awaitable, Callable, Mapping
from functools import partial
from inspect import Parameter
from typing import (
    Concatenate,
    ParamSpec,
    Protocol,
    TypeVar,
    overload,
    runtime_checkable,
)

from descanso.api.builder_base import Transformer
from descanso.api.call_arguments import CallArgumentsResolver
from descanso.api.method_descriptor import MethodBinder
from descanso.client import AsyncClient, Loader, SyncClient
from descanso.method_pipeline import MethodPipeline
from .bound import AsyncMethod, BoundMethod, SyncMethod
from .execution import Steps, run_async, run_sync
from .factory import ModelFactory
from .identity_map import IdentityMap
from .registry import Registry
from .resolution import GraphLoading
from .shapes import shape_of

_MethodResultT = TypeVar("_MethodResultT")
_MethodParamSpec = ParamSpec("_MethodParamSpec")
_BoundMethod = Callable[..., object]
Rebuild = Callable[
    [tuple[Transformer, ...]],
    "MappedMethod[_MethodParamSpec, _MethodResultT]",
]


@runtime_checkable
class IdentityMapOwner(Protocol):
    identity_map: IdentityMap


class MappedMethod(MethodBinder[_MethodParamSpec, _MethodResultT]):
    """Client method loading relationships of mapped models in its result.

    Methods without mapped models in the result work as usual.
    The client must provide `identity_map` attribute.
    """

    def __init__(
        self,
        spec: MethodPipeline[
            Concatenate[object, _MethodParamSpec],
            _MethodResultT,
        ],
        plain: MethodBinder[_MethodParamSpec, _MethodResultT],
        registry: Registry,
        loader: Loader | None,
        rebuild: Rebuild[_MethodParamSpec, _MethodResultT],
    ) -> None:
        """Use `spec` without model loading and `plain` with it.

        `rebuild` creates the method with additional transformers.
        """
        super().__init__(spec)
        self._plain = plain
        self._rebuild = rebuild
        self._registry = registry
        self._loader = loader
        self._signature = CallArgumentsResolver.from_callable(
            spec.func,
        ).signature

    @property
    def result_type(self) -> object:
        return self.spec.result_type

    @overload
    def __get__(
        self,
        instance: SyncClient,
        owner: type | None = None,
    ) -> SyncMethod[_MethodParamSpec, _MethodResultT]: ...

    @overload
    def __get__(
        self,
        instance: AsyncClient,
        owner: type | None = None,
    ) -> AsyncMethod[_MethodParamSpec, _MethodResultT]: ...

    @overload
    def __get__(
        self,
        instance: None,
        owner: type | None = None,
    ) -> "MappedMethod[_MethodParamSpec, _MethodResultT]": ...

    def __get__(
        self,
        instance: SyncClient | AsyncClient | None,
        owner: type | None = None,
    ) -> "MappedMethod[_MethodParamSpec, _MethodResultT] | _BoundMethod":
        if instance is None:
            return self
        return self._bind(instance)

    def _bind(self, client: SyncClient | AsyncClient) -> BoundMethod:
        return BoundMethod(
            self._call_for(client),
            partial(self._bind_with_options, client),
        )

    def call_sync(
        self,
        client: SyncClient,
        arguments: Mapping[str, object],
    ) -> object:
        bound: _BoundMethod = super().__get__(client)
        return bound(**arguments)

    async def call_async(
        self,
        client: AsyncClient,
        arguments: Mapping[str, object],
    ) -> object:
        bound: Callable[..., Awaitable[object]] = super().__get__(client)
        return await bound(**arguments)

    def bind_arguments(
        self,
        args: tuple[object, ...],
        kwargs: Mapping[str, object],
    ) -> dict[str, object]:
        """Return keyword arguments of a partial call, excluding the client.

        Variadic positional arguments are not supported.
        """
        bound = self._signature.bind_partial(None, *args, **kwargs)
        bound.apply_defaults()
        arguments: dict[str, object] = {}
        for name, value in list(bound.arguments.items())[1:]:
            kind = self._signature.parameters[name].kind
            if kind is Parameter.VAR_POSITIONAL and value:
                message = f"{self.spec.name}: *{name} cannot be paginated"
                raise TypeError(message)
            if kind is Parameter.VAR_KEYWORD and isinstance(value, dict):
                arguments.update(value)
            elif kind is not Parameter.VAR_POSITIONAL:
                arguments[name] = value
        return arguments

    def resolve(
        self,
        client: SyncClient | AsyncClient,
        raw: object,
        result_type: object,
    ) -> Steps[object]:
        """Create the result of the type with relationships loaded."""
        shape = shape_of(result_type, self._registry)
        if shape is None:
            if self._loader is None:
                return raw
            return self._loader.load(raw, result_type)
        factory = self._factory()
        loading = GraphLoading(self._registry, _identity_map(client), factory)
        return (yield from loading.resolve(raw, shape))

    def _call_for(self, client: SyncClient | AsyncClient) -> _BoundMethod:
        if shape_of(self.result_type, self._registry) is None:
            return self._plain.__get__(client)
        if isinstance(client, SyncClient):
            return partial(self._call_sync, client)
        return partial(self._call_async, client)

    def _bind_with_options(
        self,
        client: SyncClient | AsyncClient,
        transformers: tuple[Transformer, ...],
    ) -> object:
        return self._rebuild(transformers).__get__(client)

    def _factory(self) -> ModelFactory:
        if self._loader is None:
            message = (
                f"{self.spec.name}: response_body_loader is required "
                "to create mapped models"
            )
            raise TypeError(message)
        return ModelFactory(self._loader)

    def _call_sync(
        self,
        client: SyncClient,
        *args: object,
        **kwargs: object,
    ) -> object:
        bound: _BoundMethod = super().__get__(client)
        raw = bound(*args, **kwargs)
        return run_sync(client, self.resolve(client, raw, self.result_type))

    async def _call_async(
        self,
        client: AsyncClient,
        *args: object,
        **kwargs: object,
    ) -> object:
        bound: Callable[..., Awaitable[object]] = super().__get__(client)
        raw = await bound(*args, **kwargs)
        return await run_async(
            client,
            self.resolve(client, raw, self.result_type),
        )


def _identity_map(client: object) -> IdentityMap:
    if not isinstance(client, IdentityMapOwner):
        message = f"{type(client).__name__} must provide `identity_map`"
        raise TypeError(message)
    return client.identity_map
