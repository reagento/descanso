"""Sessions declaring sources of models and loading their relationships.

Declare sources with `source()` in a subclass of `Session` or
`AsyncSession`, then call them through a session instance.
"""

from collections.abc import (
    AsyncIterator,
    Callable,
    Coroutine,
    Iterator,
    Mapping,
    Sequence,
)
from dataclasses import dataclass, replace
from inspect import getattr_static, signature
from typing import Concatenate, Generic, ParamSpec, TypeVar, overload

from descanso.api.method_descriptor import MethodBinder
from descanso.orm.core.assemble.identity_map import IdentityMap
from descanso.orm.core.declare.paths import FieldPath, field
from descanso.orm.core.declare.registry import Registry
from descanso.orm.core.errors import (
    AsyncMethodError,
    ClientNotFoundError,
    DuplicateSourceError,
    OneResultError,
    UnexpectedDataError,
    UnknownArgumentError,
)
from descanso.orm.core.fetch.arguments import CallSignature
from descanso.orm.core.fetch.pagination import Pagination
from descanso.orm.core.fetch.source import PageReader, SourceSpec
from descanso.orm.core.resolver import (
    AsyncResolver,
    Resolver,
    SourceCall,
    check_sources,
)

_ParamSpec = ParamSpec("_ParamSpec")
_ResultT = TypeVar("_ResultT")
_ModelT = TypeVar("_ModelT")
_ClientT = TypeVar("_ClientT")


class Source(Generic[_ParamSpec, _ResultT, _ModelT]):
    """Declaration of a source in a session class, see `source()`."""

    def __init__(
        self,
        method: object,
        spec: SourceSpec[_ModelT],
    ) -> None:
        self.method = method
        self.spec = spec

    def __set_name__(self, owner: type, name: str) -> None:
        self.spec = replace(self.spec, name=f"{owner.__name__}.{name}")

    @overload
    def __get__(
        self,
        instance: None,
        owner: type | None = None,
    ) -> "Source[_ParamSpec, _ResultT, _ModelT]": ...

    @overload
    def __get__(
        self,
        instance: "AsyncSession",
        owner: type | None = None,
    ) -> "AsyncBoundSource[_ParamSpec, _ResultT, _ModelT]": ...

    @overload
    def __get__(
        self,
        instance: "Session",
        owner: type | None = None,
    ) -> "BoundSource[_ParamSpec, _ResultT, _ModelT]": ...

    def __get__(
        self,
        instance: "Session | AsyncSession | None",
        owner: type | None = None,
    ) -> object:
        if instance is None:
            return self
        return instance.bind(self)


def method_signature(
    method: MethodBinder[_ParamSpec, _ResultT] | Callable[..., object],
) -> CallSignature:
    """Return the signature of the method without the client parameter."""
    full = (
        method.signature
        if isinstance(method, MethodBinder)
        else signature(method)
    )
    parameters = list(full.parameters.values())[1:]
    return CallSignature(full.replace(parameters=parameters))


@overload
def source(
    method: MethodBinder[_ParamSpec, _ResultT],
    *,
    model: type[_ModelT],
    path: FieldPath = field,
    by: Mapping[str, str] | None = None,
    batch_size: int | None = None,
    pagination: Pagination | None = None,
) -> Source[_ParamSpec, _ResultT, _ModelT]: ...


@overload
def source(
    method: Callable[
        Concatenate[_ClientT, _ParamSpec],
        Coroutine[object, object, _ResultT],
    ],
    *,
    model: type[_ModelT],
    path: FieldPath = field,
    by: Mapping[str, str] | None = None,
    batch_size: int | None = None,
    pagination: Pagination | None = None,
) -> Source[_ParamSpec, _ResultT, _ModelT]: ...


@overload
def source(
    method: Callable[Concatenate[_ClientT, _ParamSpec], _ResultT],
    *,
    model: type[_ModelT],
    path: FieldPath = field,
    by: Mapping[str, str] | None = None,
    batch_size: int | None = None,
    pagination: Pagination | None = None,
) -> Source[_ParamSpec, _ResultT, _ModelT]: ...


def source(
    method: MethodBinder[_ParamSpec, _ResultT] | Callable[..., object],
    *,
    model: type[_ModelT],
    path: FieldPath = field,
    by: Mapping[str, str] | None = None,
    batch_size: int | None = None,
    pagination: Pagination | None = None,
) -> Source[_ParamSpec, _ResultT, _ModelT]:
    """Declare a method of a client class as a source of models.

    `method` is a method of a Descanso client or of any other client class.
    `model` is the type of models in its responses, `path` leads from a
    response to a model or a list of models. `by` maps fields of the model
    to arguments of the method receiving lists of values, it is used to load
    related models and `Session.get()`. `batch_size` limits the number of
    values per request, `pagination` describes pages of a selection.
    """
    call_signature = method_signature(method)
    for argument in (by or {}).values():
        if argument not in call_signature.names:
            raise UnknownArgumentError(repr(method), argument)
    spec = SourceSpec(
        name=repr(method),
        model=model,
        signature=call_signature,
        path=tuple(path),
        by=dict(by or {}),
        batch_size=batch_size,
        pagination=pagination,
    )
    return Source(method, spec)


@dataclass(frozen=True)
class SourceBinding(Generic[_ResultT, _ModelT]):
    """Source bound to a client of a session."""

    spec: SourceSpec[_ModelT]
    method: Callable[..., _ResultT]

    def call(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> _ResultT:
        result = self.method(*args, **kwargs)
        if isinstance(result, Coroutine):
            result.close()
            raise AsyncMethodError(self.spec.name)
        return result

    async def call_async(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> _ResultT:
        result = self.method(*args, **kwargs)
        if isinstance(result, Coroutine):
            return await result
        return result


class BaseSession:
    """Sources of a session class bound to client instances.

    Sources are checked when a session is created: every source needs one
    registered client owning its method, every relationship of models of
    sources needs a source loading the related model by its key.
    """

    def __init__(
        self,
        registry: Registry,
        clients: Mapping[type[_ClientT], _ClientT],
    ) -> None:
        self.identity_map = IdentityMap()
        declarations = sources_of(type(self))
        self._owners: dict[object, tuple[object, str]] = {
            item: owner_of(item.method, clients) for item in declarations
        }
        bindings = [self._binding(item) for item in declarations]
        self._index = source_index(bindings)
        models = [binding.spec.model for binding in bindings]
        check_sources(registry, models, self._index)

    def _binding(
        self,
        declaration: Source[_ParamSpec, _ResultT, _ModelT],
    ) -> SourceBinding[_ResultT, _ModelT]:
        client, name = self._owners[declaration]
        method: Callable[..., _ResultT] = getattr(client, name)
        return SourceBinding(declaration.spec, method)


class Session(BaseSession):
    """Loading of related models through sync clients.

    `registry` is configured mappers, `clients` are client instances keyed
    by their classes. Loaded models are reused until `identity_map` is
    cleared, different sessions never share models.
    """

    def __init__(
        self,
        registry: Registry,
        clients: Mapping[type[_ClientT], _ClientT],
    ) -> None:
        super().__init__(registry, clients)
        self._resolver = Resolver(registry, self.identity_map, self._index)

    def bind(
        self,
        declaration: Source[_ParamSpec, _ResultT, _ModelT],
    ) -> "BoundSource[_ParamSpec, _ResultT, _ModelT]":
        return BoundSource(self._resolver, self._binding(declaration))

    def get(self, model: type[_ModelT], key: object) -> _ModelT | None:
        """Return the model by primary key or None if it is not found.

        Known models are returned without requests.
        """
        return self._resolver.get(model, key)

    @overload
    def populate(self, models: list[_ModelT]) -> list[_ModelT]: ...

    @overload
    def populate(self, models: _ModelT) -> _ModelT: ...

    def populate(self, models: object) -> object:
        """Load relationships of models got without the session.

        Returns the models to use: known models replace the given ones.
        """
        roots = models if isinstance(models, list) else [models]
        if not roots:
            return []
        plan = self._resolver.plan(model_of(roots), roots)
        result = replace_roots(models, self._resolver.load(plan))
        plan.commit()
        return result


class AsyncSession(BaseSession):
    """Loading of related models through async clients.

    It works like `Session`, await calls of sources and `get()`. Sync
    methods of clients other than Descanso may be sources too.
    """

    def __init__(
        self,
        registry: Registry,
        clients: Mapping[type[_ClientT], _ClientT],
    ) -> None:
        super().__init__(registry, clients)
        self._resolver = AsyncResolver(
            registry, self.identity_map, self._index,
        )

    def bind(
        self,
        declaration: Source[_ParamSpec, _ResultT, _ModelT],
    ) -> "AsyncBoundSource[_ParamSpec, _ResultT, _ModelT]":
        return AsyncBoundSource(self._resolver, self._binding(declaration))

    async def get(self, model: type[_ModelT], key: object) -> _ModelT | None:
        """Return the model by primary key or None if it is not found.

        Known models are returned without requests.
        """
        return await self._resolver.get(model, key)

    @overload
    async def populate(self, models: list[_ModelT]) -> list[_ModelT]: ...

    @overload
    async def populate(self, models: _ModelT) -> _ModelT: ...

    async def populate(self, models: object) -> object:
        """Load relationships of models got without the session.

        Returns the models to use: known models replace the given ones.
        """
        roots = models if isinstance(models, list) else [models]
        if not roots:
            return []
        plan = self._resolver.plan(model_of(roots), roots)
        result = replace_roots(models, await self._resolver.load(plan))
        plan.commit()
        return result


class BoundSource(Generic[_ParamSpec, _ResultT, _ModelT]):
    """Source of a sync session.

    A call returns the response of the method with related models of its
    models. `one()`, `all()` and `iterate()` return models of all pages,
    `pages()` returns responses of all pages.
    """

    def __init__(
        self,
        resolver: Resolver,
        binding: SourceBinding[_ResultT, _ModelT],
    ) -> None:
        self._resolver = resolver
        self._binding = binding
        self._spec = binding.spec

    def __call__(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ResultT:
        return self._complete(self._binding.call(args, kwargs))

    def one(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ModelT:
        models = self._models(args, kwargs)
        if len(models) != 1:
            raise OneResultError(self._spec.name, len(models))
        return self._load(models)[0]

    def all(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> list[_ModelT]:
        return self._load(self._models(args, kwargs))

    def iterate(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> Iterator[_ModelT]:
        for _, page in self._read(args, kwargs):
            yield from self._load(page)

    def pages(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> Iterator[_ResultT]:
        for response, _ in self._read(args, kwargs):
            yield self._complete(response)

    def _complete(self, response: _ResultT) -> _ResultT:
        """Load relationships and put known models into the response."""
        models = self._spec.models(response)
        plan = self._resolver.plan(self._spec.model, models)
        loaded = self._resolver.load(plan)
        result = self._spec.with_models(response, loaded)
        plan.commit()
        return result

    def _load(self, models: list[_ModelT]) -> list[_ModelT]:
        plan = self._resolver.plan(self._spec.model, models)
        result = self._resolver.load(plan)
        plan.commit()
        return result

    def _models(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> list[_ModelT]:
        return [
            model
            for _, page in self._read(args, kwargs)
            for model in page
        ]

    def _read(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> Iterator[tuple[_ResultT, list[_ModelT]]]:
        arguments = self._spec.signature.bind(args, kwargs)
        reader = PageReader(self._spec, arguments, paginate=True)
        while (call := reader.next_call()) is not None:
            response = self._binding.call(*call)
            yield response, reader.accept(response)


class AsyncBoundSource(Generic[_ParamSpec, _ResultT, _ModelT]):
    """Source of an async session, it works like `BoundSource`."""

    def __init__(
        self,
        resolver: AsyncResolver,
        binding: SourceBinding[_ResultT, _ModelT],
    ) -> None:
        self._resolver = resolver
        self._binding = binding
        self._spec = binding.spec

    async def __call__(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ResultT:
        response = await self._binding.call_async(args, kwargs)
        return await self._complete(response)

    async def one(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ModelT:
        models = await self._models(args, kwargs)
        if len(models) != 1:
            raise OneResultError(self._spec.name, len(models))
        return (await self._load(models))[0]

    async def all(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> list[_ModelT]:
        return await self._load(await self._models(args, kwargs))

    async def iterate(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> AsyncIterator[_ModelT]:
        async for _, page in self._read(args, kwargs):
            for model in await self._load(page):
                yield model

    async def pages(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> AsyncIterator[_ResultT]:
        async for response, _ in self._read(args, kwargs):
            yield await self._complete(response)

    async def _complete(self, response: _ResultT) -> _ResultT:
        """Load relationships and put known models into the response."""
        models = self._spec.models(response)
        plan = self._resolver.plan(self._spec.model, models)
        loaded = await self._resolver.load(plan)
        result = self._spec.with_models(response, loaded)
        plan.commit()
        return result

    async def _load(self, models: list[_ModelT]) -> list[_ModelT]:
        plan = self._resolver.plan(self._spec.model, models)
        result = await self._resolver.load(plan)
        plan.commit()
        return result

    async def _models(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> list[_ModelT]:
        return [
            model
            async for _, page in self._read(args, kwargs)
            for model in page
        ]

    async def _read(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> AsyncIterator[tuple[_ResultT, list[_ModelT]]]:
        arguments = self._spec.signature.bind(args, kwargs)
        reader = PageReader(self._spec, arguments, paginate=True)
        while (call := reader.next_call()) is not None:
            response = await self._binding.call_async(*call)
            yield response, reader.accept(response)


def sources_of(cls: type) -> list[Source[..., object, object]]:
    """Return sources declared in the class and its bases."""
    names = dict.fromkeys(
        name for base in reversed(cls.__mro__) for name in vars(base)
    )
    return [
        value
        for name in names
        if isinstance(value := getattr_static(cls, name), Source)
    ]


def owner_of(
    method: object,
    clients: Mapping[type[_ClientT], _ClientT],
) -> tuple[object, str]:
    """Return the registered client owning the method and its name."""
    owners = [
        (client, name)
        for cls, client in clients.items()
        if (name := attribute_of(cls, client, method)) is not None
    ]
    if len(owners) != 1:
        raise ClientNotFoundError(method, [type(item) for item, _ in owners])
    return owners[0]


def attribute_of(cls: type, client: object, method: object) -> str | None:
    """Return the name of the method in the class.

    Returns None if the client does not have the method or overrides it.
    """
    for base in cls.__mro__:
        for name, value in vars(base).items():
            if value is method:
                found = getattr_static(client, name, None) is method
                return name if found else None
    return None


def source_index(
    bindings: Sequence[SourceBinding[object, object]],
) -> dict[tuple[type, str], tuple[SourceCall, str]]:
    """Return sources loading models by fields."""
    index: dict[tuple[type, str], tuple[SourceCall, str]] = {}
    for binding in bindings:
        spec = binding.spec
        for model_field, argument in (spec.by or {}).items():
            if (spec.model, model_field) in index:
                raise DuplicateSourceError(spec.model, model_field)
            index[spec.model, model_field] = (binding, argument)
    return index


def model_of(models: Sequence[object]) -> type[object]:
    """Return the class of models, they must be of one class."""
    model = type(models[0])
    for item in models:
        if type(item) is not model:
            raise UnexpectedDataError(model, item)
    return model


def replace_roots(models: object, roots: Sequence[object]) -> object:
    """Return roots in the shape of the given models."""
    return list(roots) if isinstance(models, list) else roots[0]
