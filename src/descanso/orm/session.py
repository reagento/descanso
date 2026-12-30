"""Sessions declaring sources of models and loading their relationships.

Declare sources with `source()` and `select()` in a subclass of `Session`
or `AsyncSession`, then call them through a session instance.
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
from descanso.orm.core.declare.paths import FieldPath, field, plain_steps
from descanso.orm.core.declare.registry import Registry
from descanso.orm.core.errors import (
    AsyncMethodError,
    ClientNotFoundError,
    DuplicateSourceError,
    OneResultError,
    UnexpectedDataError,
    UnknownArgumentError,
)
from descanso.orm.core.fetch.arguments import (
    BuildKwargs,
    CallBuilder,
    CallSignature,
)
from descanso.orm.core.fetch.keys import KeyArgument, key_argument
from descanso.orm.core.fetch.pagination import Pagination
from descanso.orm.core.fetch.steps import (
    PageReader,
    SelectSpec,
    SourceSpec,
    StepSpec,
)
from descanso.orm.core.resolver import (
    Loading,
    Resolver,
    StepCall,
    check_chains,
    check_sources,
    read_pages,
    run,
    run_async,
)

_ParamSpec = ParamSpec("_ParamSpec")
_ResultT = TypeVar("_ResultT")
_ModelT = TypeVar("_ModelT")
_ClientT = TypeVar("_ClientT")
_SpecT = TypeVar("_SpecT", bound=StepSpec[object])
_ResultT_co = TypeVar("_ResultT_co", covariant=True)
_ModelT_co = TypeVar("_ModelT_co", covariant=True)

# how `by` names arguments: a name for `batch()`, `batch()` or `single()`
KeysBy = Mapping[str, str | KeyArgument]


class Source(Generic[_ParamSpec, _ResultT, _ModelT]):
    """Declaration of a source in a session class, see `source()`."""

    def __init__(self, method: object, spec: SourceSpec[_ModelT]) -> None:
        self.method = method
        self.spec = spec

    def __set_name__(self, owner: type, name: str) -> None:
        self.spec = renamed(self.spec, f"{owner.__name__}.{name}")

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
        return instance.bind_source(self)


class Select(Generic[_ParamSpec, _ResultT, _ModelT]):
    """Declaration of a select in a session class, see `select()`."""

    def __init__(self, method: object, spec: SelectSpec[_ModelT]) -> None:
        self.method = method
        self.spec = spec

    def __set_name__(self, owner: type, name: str) -> None:
        self.spec = renamed(self.spec, f"{owner.__name__}.{name}")

    @overload
    def __get__(
        self,
        instance: None,
        owner: type | None = None,
    ) -> "Select[_ParamSpec, _ResultT, _ModelT]": ...

    @overload
    def __get__(
        self,
        instance: "AsyncSession",
        owner: type | None = None,
    ) -> "AsyncBoundSelect[_ParamSpec, _ResultT, _ModelT]": ...

    @overload
    def __get__(
        self,
        instance: "Session",
        owner: type | None = None,
    ) -> "BoundSelect[_ParamSpec, _ResultT, _ModelT]": ...

    def __get__(
        self,
        instance: "Session | AsyncSession | None",
        owner: type | None = None,
    ) -> object:
        if instance is None:
            return self
        return instance.bind_select(self)


def renamed(spec: _SpecT, name: str) -> _SpecT:
    return replace(spec, name=name, call=spec.call.renamed(name))


def method_signature(
    method: MethodBinder[..., _ResultT] | Callable[..., object],
) -> CallSignature:
    """Return the signature of the method without the client parameter."""
    full = (
        method.signature
        if isinstance(method, MethodBinder)
        else signature(method)
    )
    parameters = list(full.parameters.values())[1:]
    return CallSignature(full.replace(parameters=parameters))


def call_parts(
    method: MethodBinder[..., _ResultT] | Callable[..., object],
    by: KeysBy | None,
    build_kwargs: BuildKwargs | None,
) -> tuple[CallBuilder, dict[str, KeyArgument]]:
    """Return the builder of arguments and checked arguments of keys."""
    builder = CallBuilder(
        repr(method), method_signature(method), build_kwargs,
    )
    arguments = {key: key_argument(item) for key, item in (by or {}).items()}
    for argument in arguments.values():
        if not builder.inputs.accepts(argument.name):
            raise UnknownArgumentError(repr(method), argument.name)
    return builder, arguments


@overload
def source(
    method: MethodBinder[_ParamSpec, _ResultT],
    *,
    model: type[_ModelT],
    path: FieldPath = field,
    by: KeysBy | None = None,
    pagination: Pagination | None = None,
    build_kwargs: None = None,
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
    by: KeysBy | None = None,
    pagination: Pagination | None = None,
    build_kwargs: None = None,
) -> Source[_ParamSpec, _ResultT, _ModelT]: ...


@overload
def source(
    method: Callable[Concatenate[_ClientT, _ParamSpec], _ResultT],
    *,
    model: type[_ModelT],
    path: FieldPath = field,
    by: KeysBy | None = None,
    pagination: Pagination | None = None,
    build_kwargs: None = None,
) -> Source[_ParamSpec, _ResultT, _ModelT]: ...


@overload
def source(
    method: MethodBinder[..., _ResultT],
    *,
    model: type[_ModelT],
    path: FieldPath = field,
    by: KeysBy | None = None,
    pagination: Pagination | None = None,
    build_kwargs: Callable[_ParamSpec, Mapping[str, object]],
) -> Source[_ParamSpec, _ResultT, _ModelT]: ...


@overload
def source(
    method: Callable[..., Coroutine[object, object, _ResultT]],
    *,
    model: type[_ModelT],
    path: FieldPath = field,
    by: KeysBy | None = None,
    pagination: Pagination | None = None,
    build_kwargs: Callable[_ParamSpec, Mapping[str, object]],
) -> Source[_ParamSpec, _ResultT, _ModelT]: ...


@overload
def source(
    method: Callable[..., _ResultT],
    *,
    model: type[_ModelT],
    path: FieldPath = field,
    by: KeysBy | None = None,
    pagination: Pagination | None = None,
    build_kwargs: Callable[_ParamSpec, Mapping[str, object]],
) -> Source[_ParamSpec, _ResultT, _ModelT]: ...


def source(
    method: MethodBinder[..., _ResultT] | Callable[..., object],
    *,
    model: type[_ModelT],
    path: FieldPath = field,
    by: KeysBy | None = None,
    pagination: Pagination | None = None,
    build_kwargs: Callable[_ParamSpec, Mapping[str, object]] | None = None,
) -> Source[_ParamSpec, _ResultT, _ModelT]:
    """Declare a method of a client class as a source of models.

    `method` is a method of a Descanso client or of any other client class.
    `model` is the type of models in its responses, `path` leads from
    a response to a model or a list of models. `by` maps keys of the model
    to arguments receiving their values: a name or `batch()` passes lists,
    `single()` passes one value per call. It is used to load related
    models and by `Session.get()`. `pagination` describes pages of
    a selection. `build_kwargs` builds keyword arguments of the method from
    arguments of the source and parameters of pages.
    """
    builder, arguments = call_parts(method, by, build_kwargs)
    spec = SourceSpec(
        name=repr(method),
        model=model,
        call=builder,
        by=arguments,
        pagination=pagination,
        path=plain_steps(path, repr(method)),
    )
    return Source(method, spec)


@overload
def select(
    method: MethodBinder[_ParamSpec, _ResultT],
    *,
    model: type[_ModelT],
    keys: FieldPath,
    by: KeysBy | None = None,
    resolve_by: str | None = None,
    group_by: FieldPath | None = None,
    pagination: Pagination | None = None,
    build_kwargs: None = None,
) -> Select[_ParamSpec, _ResultT, _ModelT]: ...


@overload
def select(
    method: Callable[
        Concatenate[_ClientT, _ParamSpec],
        Coroutine[object, object, _ResultT],
    ],
    *,
    model: type[_ModelT],
    keys: FieldPath,
    by: KeysBy | None = None,
    resolve_by: str | None = None,
    group_by: FieldPath | None = None,
    pagination: Pagination | None = None,
    build_kwargs: None = None,
) -> Select[_ParamSpec, _ResultT, _ModelT]: ...


@overload
def select(
    method: Callable[Concatenate[_ClientT, _ParamSpec], _ResultT],
    *,
    model: type[_ModelT],
    keys: FieldPath,
    by: KeysBy | None = None,
    resolve_by: str | None = None,
    group_by: FieldPath | None = None,
    pagination: Pagination | None = None,
    build_kwargs: None = None,
) -> Select[_ParamSpec, _ResultT, _ModelT]: ...


@overload
def select(
    method: MethodBinder[..., _ResultT],
    *,
    model: type[_ModelT],
    keys: FieldPath,
    by: KeysBy | None = None,
    resolve_by: str | None = None,
    group_by: FieldPath | None = None,
    pagination: Pagination | None = None,
    build_kwargs: Callable[_ParamSpec, Mapping[str, object]],
) -> Select[_ParamSpec, _ResultT, _ModelT]: ...


@overload
def select(
    method: Callable[..., Coroutine[object, object, _ResultT]],
    *,
    model: type[_ModelT],
    keys: FieldPath,
    by: KeysBy | None = None,
    resolve_by: str | None = None,
    group_by: FieldPath | None = None,
    pagination: Pagination | None = None,
    build_kwargs: Callable[_ParamSpec, Mapping[str, object]],
) -> Select[_ParamSpec, _ResultT, _ModelT]: ...


@overload
def select(
    method: Callable[..., _ResultT],
    *,
    model: type[_ModelT],
    keys: FieldPath,
    by: KeysBy | None = None,
    resolve_by: str | None = None,
    group_by: FieldPath | None = None,
    pagination: Pagination | None = None,
    build_kwargs: Callable[_ParamSpec, Mapping[str, object]],
) -> Select[_ParamSpec, _ResultT, _ModelT]: ...


def select(
    method: MethodBinder[..., _ResultT] | Callable[..., object],
    *,
    model: type[_ModelT],
    keys: FieldPath,
    by: KeysBy | None = None,
    resolve_by: str | None = None,
    group_by: FieldPath | None = None,
    pagination: Pagination | None = None,
    build_kwargs: Callable[_ParamSpec, Mapping[str, object]] | None = None,
) -> Select[_ParamSpec, _ResultT, _ModelT]:
    """Declare a method returning keys of models as a step of a chain.

    `keys` leads from a response to the found keys. They are passed to the
    source or select loading `model` by `resolve_by`, by the primary key if
    it is None. `group_by` leads to values of the key of this select, one
    per found key, it tells which found keys belong to which value when
    lists of values are passed. Other parameters work like in `source()`.
    """
    builder, arguments = call_parts(method, by, build_kwargs)
    spec = SelectSpec(
        name=repr(method),
        model=model,
        call=builder,
        by=arguments,
        pagination=pagination,
        keys=tuple(keys),
        group_by=None if group_by is None else tuple(group_by),
        resolve_by=resolve_by,
    )
    return Select(method, spec)


@dataclass(frozen=True)
class StepBinding(Generic[_ResultT_co, _ModelT_co]):
    """Source or select bound to a client of a session."""

    spec: StepSpec[_ModelT_co]
    method: Callable[..., _ResultT_co]

    def call(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> _ResultT_co:
        result = self.method(*args, **kwargs)
        if isinstance(result, Coroutine):
            result.close()
            raise AsyncMethodError(self.spec.name)
        return result

    async def call_async(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> _ResultT_co:
        result = self.method(*args, **kwargs)
        if isinstance(result, Coroutine):
            return await result
        return result

    def first_page(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> tuple[list[object], dict[str, object]]:
        """Return arguments of the method for a call of the declaration."""
        return self.reader(args, kwargs).first_call()

    def reader(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> PageReader:
        """Return the reader of all pages for a call of the declaration."""
        return PageReader(self.spec, self.spec.call.inputs.bind(args, kwargs))


class BaseSession:
    """Sources and selects of a session class bound to client instances.

    They are checked when a session is created: every declaration needs
    one registered client owning its method, every relationship of their
    models needs a source or select loading the related model by its key,
    every select needs a chain of steps ending with a source.
    """

    def __init__(
        self,
        registry: Registry,
        clients: Mapping[type[_ClientT], _ClientT],
    ) -> None:
        self.identity_map = IdentityMap()
        declarations = declarations_of(type(self))
        self._owners: dict[object, tuple[object, str]] = {
            item: owner_of(item.method, clients) for item in declarations
        }
        bindings = [self._binding(item) for item in declarations]
        index = step_index(bindings)
        selects = [
            binding.spec for binding in bindings
            if isinstance(binding.spec, SelectSpec)
        ]
        check_chains(registry, selects, index)
        models = [binding.spec.model for binding in bindings]
        check_sources(registry, models, index)
        self._resolver = Resolver(registry, self.identity_map, index)

    def _binding(
        self,
        declaration: "Source[..., _ResultT, _ModelT] | "
        "Select[..., _ResultT, _ModelT]",
    ) -> StepBinding[_ResultT, _ModelT]:
        client, name = self._owners[declaration]
        method: Callable[..., _ResultT] = getattr(client, name)
        return StepBinding(declaration.spec, method)


class Session(BaseSession):
    """Loading of related models through sync clients.

    `registry` is configured mappers, `clients` are client instances keyed
    by their classes. Loaded models are reused until `identity_map` is
    cleared, different sessions never share models.
    """

    def bind_source(
        self,
        declaration: Source[_ParamSpec, _ResultT, _ModelT],
    ) -> "BoundSource[_ParamSpec, _ResultT, _ModelT]":
        return BoundSource(
            self._resolver, self._binding(declaration), declaration.spec,
        )

    def bind_select(
        self,
        declaration: Select[_ParamSpec, _ResultT, _ModelT],
    ) -> "BoundSelect[_ParamSpec, _ResultT, _ModelT]":
        return BoundSelect(
            self._resolver, self._binding(declaration), declaration.spec,
        )

    def get(self, model: type[_ModelT], key: object) -> _ModelT | None:
        """Return the model by primary key or None if it is not found.

        Known models are returned without requests.
        """
        return run(self._resolver.get(model, key))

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
        loading = self._resolver.load_roots(model_of(roots), roots)
        return replace_roots(models, run(loading))


class AsyncSession(BaseSession):
    """Loading of related models through async clients.

    It works like `Session`, await calls of sources and `get()`. Sync
    methods of clients other than Descanso may be sources too.
    """

    def bind_source(
        self,
        declaration: Source[_ParamSpec, _ResultT, _ModelT],
    ) -> "AsyncBoundSource[_ParamSpec, _ResultT, _ModelT]":
        return AsyncBoundSource(
            self._resolver, self._binding(declaration), declaration.spec,
        )

    def bind_select(
        self,
        declaration: Select[_ParamSpec, _ResultT, _ModelT],
    ) -> "AsyncBoundSelect[_ParamSpec, _ResultT, _ModelT]":
        return AsyncBoundSelect(
            self._resolver, self._binding(declaration), declaration.spec,
        )

    async def get(self, model: type[_ModelT], key: object) -> _ModelT | None:
        """Return the model by primary key or None if it is not found.

        Known models are returned without requests.
        """
        return await run_async(self._resolver.get(model, key))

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
        loading = self._resolver.load_roots(model_of(roots), roots)
        return replace_roots(models, await run_async(loading))


def source_models(
    binding: StepBinding[object, object],
    spec: SourceSpec[_ModelT],
    reader: PageReader,
) -> Loading[list[_ModelT]]:
    """Return models of all pages of a source."""
    return (yield from read_pages(binding, reader, spec.models))


def select_keys(
    binding: StepBinding[object, object],
    spec: SelectSpec[object],
    reader: PageReader,
) -> Loading[list[object]]:
    """Return keys found on all pages of a select."""
    return (yield from read_pages(binding, reader, spec.found_keys))


def found_models(
    resolver: Resolver,
    binding: StepBinding[object, object],
    spec: SelectSpec[_ModelT],
    reader: PageReader,
    *,
    one: bool,
) -> Loading[list[_ModelT]]:
    """Return models of keys found on all pages of a select."""
    keys = yield from select_keys(binding, spec, reader)
    return (yield from resolver.load_found(spec, keys, one=one))


class BoundSource(Generic[_ParamSpec, _ResultT, _ModelT]):
    """Source of a sync session.

    A call returns the response of one page with related models of its
    models. `one()`, `all()` and `iterate()` return models of all pages,
    `pages()` returns responses of all pages.
    """

    def __init__(
        self,
        resolver: Resolver,
        binding: StepBinding[_ResultT, _ModelT],
        spec: SourceSpec[_ModelT],
    ) -> None:
        self._resolver = resolver
        self._binding = binding
        self._spec = spec

    def __call__(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ResultT:
        response = self._binding.call(*self._binding.first_page(args, kwargs))
        return run(self._resolver.complete(self._spec, response))

    def one(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ModelT:
        reader = self._binding.reader(args, kwargs)
        models = run(source_models(self._binding, self._spec, reader))
        if len(models) != 1:
            raise OneResultError(self._spec.name, len(models))
        return self._load(models)[0]

    def all(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> list[_ModelT]:
        reader = self._binding.reader(args, kwargs)
        models = run(source_models(self._binding, self._spec, reader))
        return self._load(models)

    def iterate(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> Iterator[_ModelT]:
        for response in responses(self._binding, args, kwargs):
            yield from self._load(self._spec.models(response))

    def pages(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> Iterator[_ResultT]:
        for response in responses(self._binding, args, kwargs):
            yield run(self._resolver.complete(self._spec, response))

    def _load(self, models: Sequence[_ModelT]) -> list[_ModelT]:
        return run(self._resolver.load_roots(self._spec.model, models))


class BoundSelect(Generic[_ParamSpec, _ResultT, _ModelT]):
    """Select of a sync session.

    A call returns the response of one page, `pages()` returns responses
    of all pages and `keys()` returns keys found on them, without loading
    models. `one()`, `all()` and `iterate()` load models of found keys
    through the chain of steps with their relationships.
    """

    def __init__(
        self,
        resolver: Resolver,
        binding: StepBinding[_ResultT, _ModelT],
        spec: SelectSpec[_ModelT],
    ) -> None:
        self._resolver = resolver
        self._binding = binding
        self._spec = spec

    def __call__(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ResultT:
        return self._binding.call(*self._binding.first_page(args, kwargs))

    def pages(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> Iterator[_ResultT]:
        return responses(self._binding, args, kwargs)

    def keys(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> list[object]:
        reader = self._binding.reader(args, kwargs)
        return run(select_keys(self._binding, self._spec, reader))

    def one(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ModelT:
        return self._found(args, kwargs, one=True)[0]

    def all(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> list[_ModelT]:
        return self._found(args, kwargs, one=False)

    def iterate(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> Iterator[_ModelT]:
        for response in responses(self._binding, args, kwargs):
            keys = self._spec.found_keys(response)
            yield from run(self._resolver.load_found(self._spec, keys))

    def _found(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
        *,
        one: bool,
    ) -> list[_ModelT]:
        reader = self._binding.reader(args, kwargs)
        return run(found_models(
            self._resolver, self._binding, self._spec, reader, one=one,
        ))


def responses(
    binding: StepBinding[_ResultT, object],
    args: Sequence[object],
    kwargs: Mapping[str, object],
) -> Iterator[_ResultT]:
    """Yield responses of all pages, the next page is requested lazily."""
    reader = binding.reader(args, kwargs)
    while (call := reader.next_call()) is not None:
        response = binding.call(*call)
        reader.accept(response)
        yield response


async def async_responses(
    binding: StepBinding[_ResultT, object],
    args: Sequence[object],
    kwargs: Mapping[str, object],
) -> AsyncIterator[_ResultT]:
    """Yield responses of all pages, the next page is requested lazily."""
    reader = binding.reader(args, kwargs)
    while (call := reader.next_call()) is not None:
        response = await binding.call_async(*call)
        reader.accept(response)
        yield response


class AsyncBoundSource(Generic[_ParamSpec, _ResultT, _ModelT]):
    """Source of an async session, it works like `BoundSource`."""

    def __init__(
        self,
        resolver: Resolver,
        binding: StepBinding[_ResultT, _ModelT],
        spec: SourceSpec[_ModelT],
    ) -> None:
        self._resolver = resolver
        self._binding = binding
        self._spec = spec

    async def __call__(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ResultT:
        call = self._binding.first_page(args, kwargs)
        response = await self._binding.call_async(*call)
        return await run_async(self._resolver.complete(self._spec, response))

    async def one(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ModelT:
        reader = self._binding.reader(args, kwargs)
        loading = source_models(self._binding, self._spec, reader)
        models = await run_async(loading)
        if len(models) != 1:
            raise OneResultError(self._spec.name, len(models))
        return (await self._load(models))[0]

    async def all(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> list[_ModelT]:
        reader = self._binding.reader(args, kwargs)
        loading = source_models(self._binding, self._spec, reader)
        return await self._load(await run_async(loading))

    async def iterate(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> AsyncIterator[_ModelT]:
        async for response in async_responses(self._binding, args, kwargs):
            for model in await self._load(self._spec.models(response)):
                yield model

    async def pages(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> AsyncIterator[_ResultT]:
        async for response in async_responses(self._binding, args, kwargs):
            loading = self._resolver.complete(self._spec, response)
            yield await run_async(loading)

    async def _load(self, models: Sequence[_ModelT]) -> list[_ModelT]:
        loading = self._resolver.load_roots(self._spec.model, models)
        return await run_async(loading)


class AsyncBoundSelect(Generic[_ParamSpec, _ResultT, _ModelT]):
    """Select of an async session, it works like `BoundSelect`."""

    def __init__(
        self,
        resolver: Resolver,
        binding: StepBinding[_ResultT, _ModelT],
        spec: SelectSpec[_ModelT],
    ) -> None:
        self._resolver = resolver
        self._binding = binding
        self._spec = spec

    async def __call__(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ResultT:
        call = self._binding.first_page(args, kwargs)
        return await self._binding.call_async(*call)

    def pages(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> AsyncIterator[_ResultT]:
        return async_responses(self._binding, args, kwargs)

    async def keys(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> list[object]:
        reader = self._binding.reader(args, kwargs)
        return await run_async(select_keys(self._binding, self._spec, reader))

    async def one(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ModelT:
        return (await self._found(args, kwargs, one=True))[0]

    async def all(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> list[_ModelT]:
        return await self._found(args, kwargs, one=False)

    async def iterate(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> AsyncIterator[_ModelT]:
        async for response in async_responses(self._binding, args, kwargs):
            keys = self._spec.found_keys(response)
            loading = self._resolver.load_found(self._spec, keys)
            for model in await run_async(loading):
                yield model

    async def _found(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
        *,
        one: bool,
    ) -> list[_ModelT]:
        reader = self._binding.reader(args, kwargs)
        return await run_async(found_models(
            self._resolver, self._binding, self._spec, reader, one=one,
        ))


def declarations_of(
    cls: type,
) -> list[Source[..., object, object] | Select[..., object, object]]:
    """Return sources and selects declared in the class and its bases."""
    names = dict.fromkeys(
        name for base in reversed(cls.__mro__) for name in vars(base)
    )
    return [
        value
        for name in names
        if isinstance(value := getattr_static(cls, name), Source | Select)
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


def step_index(
    bindings: Sequence[StepCall],
) -> dict[tuple[type, str], tuple[StepCall, KeyArgument]]:
    """Return steps loading models by keys."""
    index: dict[tuple[type, str], tuple[StepCall, KeyArgument]] = {}
    for binding in bindings:
        spec = binding.spec
        for key, argument in spec.by.items():
            if (spec.model, key) in index:
                raise DuplicateSourceError(spec.model, key)
            index[spec.model, key] = (binding, argument)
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
