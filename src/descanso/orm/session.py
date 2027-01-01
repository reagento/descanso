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
from functools import partial
from inspect import getattr_static, signature
from typing import Concatenate, Generic, ParamSpec, TypeVar, overload

from descanso.api.method_descriptor import MethodBinder
from descanso.orm.core._key import Key, is_valid_key
from descanso.orm.core.assemble.identity_map import IdentityMap
from descanso.orm.core.declare.paths import FieldPath, field, plain_steps
from descanso.orm.core.declare.registry import Registry
from descanso.orm.core.errors import (
    AsyncMethodError,
    ClientNotFoundError,
    DuplicateSourceError,
    KeyDeclarationError,
    OneResultError,
    UnexpectedDataError,
    UnknownArgumentError,
)
from descanso.orm.core.execution import (
    AsyncExecutor,
    AsyncRunner,
    Executor,
    Loading,
    Runner,
    StepCall,
)
from descanso.orm.core.fetch.arguments import CallSignature
from descanso.orm.core.fetch.keys import KeyArgument, key_argument
from descanso.orm.core.fetch.pagination import Pagination
from descanso.orm.core.fetch.steps import (
    PageReader,
    SelectSpec,
    SourceSpec,
    StepSpec,
)
from descanso.orm.core.resolver import (
    Resolver,
    check_chains,
    check_sources,
    read_pages,
)

_ParamSpec = ParamSpec("_ParamSpec")
_ResultT = TypeVar("_ResultT")
_ModelT = TypeVar("_ModelT")
_ClientT = TypeVar("_ClientT")
_ResultT_co = TypeVar("_ResultT_co", covariant=True)
_ModelT_co = TypeVar("_ModelT_co", covariant=True)

# arguments of keys in `by`: `batch()`, `single()` or a name for `batch()`
# a dict declared apart from the call is typed as `dict[Key, ...]`
KeysBy = Mapping[Key, str | KeyArgument]


class Source(Generic[_ParamSpec, _ResultT, _ModelT]):
    """Declaration of a source in a session class, see `source()`."""

    def __init__(self, method: object, spec: SourceSpec[_ModelT]) -> None:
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
        return instance.bind_source(self)


class Select(Generic[_ParamSpec, _ResultT, _ModelT]):
    """Declaration of a select in a session class, see `select()`."""

    def __init__(self, method: object, spec: SelectSpec[_ModelT]) -> None:
        self.method = method
        self.spec = spec

    def __set_name__(self, owner: type, name: str) -> None:
        self.spec = replace(self.spec, name=f"{owner.__name__}.{name}")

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


def key_arguments(
    method: object,
    call_signature: CallSignature,
    by: KeysBy | None,
) -> dict[Key, KeyArgument]:
    """Return arguments of keys, they must be accepted by the method."""
    arguments = {key: key_argument(item) for key, item in (by or {}).items()}
    for argument in arguments.values():
        if not call_signature.accepts(argument.name):
            raise UnknownArgumentError(repr(method), argument.name)
    return arguments


@overload
def source(
    method: MethodBinder[_ParamSpec, _ResultT],
    *,
    model: type[_ModelT],
    path: FieldPath = field,
    by: KeysBy | None = None,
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
    by: KeysBy | None = None,
    pagination: Pagination | None = None,
) -> Source[_ParamSpec, _ResultT, _ModelT]: ...


@overload
def source(
    method: Callable[Concatenate[_ClientT, _ParamSpec], _ResultT],
    *,
    model: type[_ModelT],
    path: FieldPath = field,
    by: KeysBy | None = None,
    pagination: Pagination | None = None,
) -> Source[_ParamSpec, _ResultT, _ModelT]: ...


def source(
    method: MethodBinder[_ParamSpec, _ResultT] | Callable[..., object],
    *,
    model: type[_ModelT],
    path: FieldPath = field,
    by: KeysBy | None = None,
    pagination: Pagination | None = None,
) -> Source[_ParamSpec, _ResultT, _ModelT]:
    """Declare a method of a client class as a source of models.

    `method` is a method of a Descanso client or of any other client class.
    `model` is the type of models in its responses, `path` leads from
    a response to a model or a list of models. `by` maps keys of the model
    to arguments receiving their values: a name or `batch()` passes lists,
    `single()` passes one value per call. It is used to load related
    models and by `Session.get()`. `pagination` describes pages of
    a selection.
    """
    call_signature = method_signature(method)
    spec = SourceSpec(
        name=repr(method),
        model=model,
        signature=call_signature,
        by=key_arguments(method, call_signature, by),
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
    resolve_by: Key | None = None,
    group_by: FieldPath | None = None,
    pagination: Pagination | None = None,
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
    resolve_by: Key | None = None,
    group_by: FieldPath | None = None,
    pagination: Pagination | None = None,
) -> Select[_ParamSpec, _ResultT, _ModelT]: ...


@overload
def select(
    method: Callable[Concatenate[_ClientT, _ParamSpec], _ResultT],
    *,
    model: type[_ModelT],
    keys: FieldPath,
    by: KeysBy | None = None,
    resolve_by: Key | None = None,
    group_by: FieldPath | None = None,
    pagination: Pagination | None = None,
) -> Select[_ParamSpec, _ResultT, _ModelT]: ...


def select(
    method: MethodBinder[_ParamSpec, _ResultT] | Callable[..., object],
    *,
    model: type[_ModelT],
    keys: FieldPath,
    by: KeysBy | None = None,
    resolve_by: Key | None = None,
    group_by: FieldPath | None = None,
    pagination: Pagination | None = None,
) -> Select[_ParamSpec, _ResultT, _ModelT]:
    """Declare a method returning keys of models as a step of a chain.

    `keys` leads from a response to the found keys. They are passed to the
    source or select loading `model` by `resolve_by`, by the primary key if
    it is None. `group_by` leads to values of the key of this select, one
    per found key, it tells which found keys belong to which value when
    lists of values are passed. Other parameters work like in `source()`.
    """
    call_signature = method_signature(method)
    spec = SelectSpec(
        name=repr(method),
        model=model,
        signature=call_signature,
        by=key_arguments(method, call_signature, by),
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
        return PageReader(self.spec, self.spec.signature.bind(args, kwargs))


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
        *,
        concurrent: bool = False,
    ) -> None:
        """`concurrent` tells if independent calls may run at once."""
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
        self._resolver = Resolver(
            registry, self.identity_map, index, concurrent=concurrent,
        )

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
    cleared, different sessions never share models. Without `executor`
    methods are called one by one. With an executor, such as
    `ThreadPoolExecutor`, independent calls run concurrently in its
    threads, see `Executor`. The executor is owned by the caller.
    """

    def __init__(
        self,
        registry: Registry,
        clients: Mapping[type[_ClientT], _ClientT],
        *,
        executor: Executor | None = None,
    ) -> None:
        super().__init__(registry, clients, concurrent=executor is not None)
        self._runner = Runner(executor)

    def bind_source(
        self,
        declaration: Source[_ParamSpec, _ResultT, _ModelT],
    ) -> "BoundSource[_ParamSpec, _ResultT, _ModelT]":
        return BoundSource(
            self._resolver,
            self._runner,
            self._binding(declaration),
            declaration.spec,
        )

    def bind_select(
        self,
        declaration: Select[_ParamSpec, _ResultT, _ModelT],
    ) -> "BoundSelect[_ParamSpec, _ResultT, _ModelT]":
        return BoundSelect(
            self._resolver,
            self._runner,
            self._binding(declaration),
            declaration.spec,
        )

    def get(
        self,
        model: type[_ModelT],
        key: object,
        *,
        by: Key | None = None,
    ) -> _ModelT | None:
        """Return the model by primary key or unique key `by`, None if absent.

        `by` names a unique key to find the model by, such as ``"email"``
        or ``("tenant_id", "username")``. Known models and missing values
        of unique keys are returned without requests.
        """
        return self._runner.run(self._resolver.get(model, key, by))

    @overload
    def populate(self, models: list[_ModelT]) -> list[_ModelT]: ...

    @overload
    def populate(self, models: _ModelT) -> _ModelT: ...

    def populate(self, models: object) -> object:
        """Load relationships of models got without the session.

        Returns the models to use: known models replace the given ones.
        """
        return self._runner.run(populated(self._resolver, models))


class AsyncSession(BaseSession):
    """Loading of related models through async clients.

    It works like `Session`, await calls of sources and `get()`. Sync
    methods of clients other than Descanso may be sources too. With
    `executor` independent calls run concurrently, `AsyncioExecutor` limits
    their number. Without it methods are called one by one.
    """

    def __init__(
        self,
        registry: Registry,
        clients: Mapping[type[_ClientT], _ClientT],
        *,
        executor: AsyncExecutor | None = None,
    ) -> None:
        super().__init__(registry, clients, concurrent=executor is not None)
        self._runner = AsyncRunner(executor)

    def bind_source(
        self,
        declaration: Source[_ParamSpec, _ResultT, _ModelT],
    ) -> "AsyncBoundSource[_ParamSpec, _ResultT, _ModelT]":
        return AsyncBoundSource(
            self._resolver,
            self._runner,
            self._binding(declaration),
            declaration.spec,
        )

    def bind_select(
        self,
        declaration: Select[_ParamSpec, _ResultT, _ModelT],
    ) -> "AsyncBoundSelect[_ParamSpec, _ResultT, _ModelT]":
        return AsyncBoundSelect(
            self._resolver,
            self._runner,
            self._binding(declaration),
            declaration.spec,
        )

    async def get(
        self,
        model: type[_ModelT],
        key: object,
        *,
        by: Key | None = None,
    ) -> _ModelT | None:
        """Return the model by primary key or unique key `by`, None if absent.

        `by` names a unique key, see `Session.get()`.
        """
        return await self._runner.run(self._resolver.get(model, key, by))

    @overload
    async def populate(self, models: list[_ModelT]) -> list[_ModelT]: ...

    @overload
    async def populate(self, models: _ModelT) -> _ModelT: ...

    async def populate(self, models: object) -> object:
        """Load relationships of models got without the session.

        Returns the models to use: known models replace the given ones.
        """
        return await self._runner.run(populated(self._resolver, models))


def populated(resolver: Resolver, models: object) -> Loading[object]:
    """Load relationships of a model or a list of models.

    Returns them in the same shape, known models replace the given ones.
    """
    roots = models if isinstance(models, list) else [models]
    if not roots:
        return []
    loaded = yield from resolver.load_roots(model_of(roots), roots)
    return replace_roots(models, loaded)


def source_models(
    resolver: Resolver,
    binding: StepBinding[object, object],
    spec: SourceSpec[_ModelT],
    reader: PageReader,
    *,
    one: bool,
) -> Loading[list[_ModelT]]:
    """Load models of all pages of a source with their relationships.

    If `one` is true, exactly one model must be found.
    """
    models = yield from read_pages(binding, reader, spec.models)
    if one and len(models) != 1:
        raise OneResultError(spec.name, len(models))
    return (yield from resolver.load_roots(spec.model, models))


def select_keys(
    binding: StepBinding[object, object],
    spec: SelectSpec[object],
    reader: PageReader,
) -> Loading[list[object]]:
    """Return keys found on all pages of a select, in order with repeats."""
    return (yield from read_pages(binding, reader, spec.found_keys))


def found_models(
    resolver: Resolver,
    binding: StepBinding[object, object],
    spec: SelectSpec[_ModelT],
    reader: PageReader,
    *,
    one: bool,
) -> Loading[list[_ModelT]]:
    """Load models of keys found on all pages with their relationships."""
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
        runner: Runner,
        binding: StepBinding[_ResultT, _ModelT],
        spec: SourceSpec[_ModelT],
    ) -> None:
        self._resolver = resolver
        self._runner = runner
        self._binding = binding
        self._spec = spec

    def __call__(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ResultT:
        call = self._binding.first_page(args, kwargs)
        response = self._runner.call(partial(self._binding.call, *call))
        return self._runner.run(self._resolver.complete(self._spec, response))

    def one(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ModelT:
        return self._models(args, kwargs, one=True)[0]

    def all(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> list[_ModelT]:
        return self._models(args, kwargs, one=False)

    def iterate(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> Iterator[_ModelT]:
        for response in responses(self._runner, self._binding, args, kwargs):
            yield from self._load(self._spec.models(response))

    def pages(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> Iterator[_ResultT]:
        for response in responses(self._runner, self._binding, args, kwargs):
            loading = self._resolver.complete(self._spec, response)
            yield self._runner.run(loading)

    def _load(self, models: Sequence[_ModelT]) -> list[_ModelT]:
        loading = self._resolver.load_roots(self._spec.model, models)
        return self._runner.run(loading)

    def _models(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
        *,
        one: bool,
    ) -> list[_ModelT]:
        reader = self._binding.reader(args, kwargs)
        return self._runner.run(source_models(
            self._resolver, self._binding, self._spec, reader, one=one,
        ))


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
        runner: Runner,
        binding: StepBinding[_ResultT, _ModelT],
        spec: SelectSpec[_ModelT],
    ) -> None:
        self._resolver = resolver
        self._runner = runner
        self._binding = binding
        self._spec = spec

    def __call__(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ResultT:
        call = self._binding.first_page(args, kwargs)
        return self._runner.call(partial(self._binding.call, *call))

    def pages(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> Iterator[_ResultT]:
        return responses(self._runner, self._binding, args, kwargs)

    def keys(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> list[object]:
        reader = self._binding.reader(args, kwargs)
        return self._runner.run(select_keys(self._binding, self._spec, reader))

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
        for response in responses(self._runner, self._binding, args, kwargs):
            keys = self._spec.found_keys(response)
            loading = self._resolver.load_found(self._spec, keys)
            yield from self._runner.run(loading)

    def _found(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
        *,
        one: bool,
    ) -> list[_ModelT]:
        reader = self._binding.reader(args, kwargs)
        return self._runner.run(found_models(
            self._resolver, self._binding, self._spec, reader, one=one,
        ))


def responses(
    runner: Runner,
    binding: StepBinding[_ResultT, object],
    args: Sequence[object],
    kwargs: Mapping[str, object],
) -> Iterator[_ResultT]:
    """Yield responses of all pages, the next page is requested lazily."""
    reader = binding.reader(args, kwargs)
    while (call := reader.next_call()) is not None:
        response = runner.call(partial(binding.call, *call))
        reader.accept(response)
        yield response


async def async_responses(
    runner: AsyncRunner,
    binding: StepBinding[_ResultT, object],
    args: Sequence[object],
    kwargs: Mapping[str, object],
) -> AsyncIterator[_ResultT]:
    """Yield responses of all pages, the next page is requested lazily."""
    reader = binding.reader(args, kwargs)
    while (call := reader.next_call()) is not None:
        response = await runner.call(partial(binding.call_async, *call))
        reader.accept(response)
        yield response


class AsyncBoundSource(Generic[_ParamSpec, _ResultT, _ModelT]):
    """Source of an async session, it works like `BoundSource`."""

    def __init__(
        self,
        resolver: Resolver,
        runner: AsyncRunner,
        binding: StepBinding[_ResultT, _ModelT],
        spec: SourceSpec[_ModelT],
    ) -> None:
        self._resolver = resolver
        self._runner = runner
        self._binding = binding
        self._spec = spec

    async def __call__(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ResultT:
        call = self._binding.first_page(args, kwargs)
        response = await self._runner.call(
            partial(self._binding.call_async, *call),
        )
        loading = self._resolver.complete(self._spec, response)
        return await self._runner.run(loading)

    async def one(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ModelT:
        return (await self._models(args, kwargs, one=True))[0]

    async def all(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> list[_ModelT]:
        return await self._models(args, kwargs, one=False)

    async def iterate(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> AsyncIterator[_ModelT]:
        pages = async_responses(self._runner, self._binding, args, kwargs)
        async for response in pages:
            for model in await self._load(self._spec.models(response)):
                yield model

    async def pages(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> AsyncIterator[_ResultT]:
        pages = async_responses(self._runner, self._binding, args, kwargs)
        async for response in pages:
            loading = self._resolver.complete(self._spec, response)
            yield await self._runner.run(loading)

    async def _load(self, models: Sequence[_ModelT]) -> list[_ModelT]:
        loading = self._resolver.load_roots(self._spec.model, models)
        return await self._runner.run(loading)

    async def _models(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
        *,
        one: bool,
    ) -> list[_ModelT]:
        reader = self._binding.reader(args, kwargs)
        return await self._runner.run(source_models(
            self._resolver, self._binding, self._spec, reader, one=one,
        ))


class AsyncBoundSelect(Generic[_ParamSpec, _ResultT, _ModelT]):
    """Select of an async session, it works like `BoundSelect`."""

    def __init__(
        self,
        resolver: Resolver,
        runner: AsyncRunner,
        binding: StepBinding[_ResultT, _ModelT],
        spec: SelectSpec[_ModelT],
    ) -> None:
        self._resolver = resolver
        self._runner = runner
        self._binding = binding
        self._spec = spec

    async def __call__(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ResultT:
        call = self._binding.first_page(args, kwargs)
        return await self._runner.call(
            partial(self._binding.call_async, *call),
        )

    def pages(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> AsyncIterator[_ResultT]:
        return async_responses(self._runner, self._binding, args, kwargs)

    async def keys(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> list[object]:
        reader = self._binding.reader(args, kwargs)
        loading = select_keys(self._binding, self._spec, reader)
        return await self._runner.run(loading)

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
        pages = async_responses(self._runner, self._binding, args, kwargs)
        async for response in pages:
            keys = self._spec.found_keys(response)
            loading = self._resolver.load_found(self._spec, keys)
            for model in await self._runner.run(loading):
                yield model

    async def _found(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
        *,
        one: bool,
    ) -> list[_ModelT]:
        reader = self._binding.reader(args, kwargs)
        return await self._runner.run(found_models(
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
) -> dict[tuple[type, Key], tuple[StepCall, KeyArgument]]:
    """Return steps loading models by keys."""
    index: dict[tuple[type, Key], tuple[StepCall, KeyArgument]] = {}
    for binding in bindings:
        spec = binding.spec
        keys = list(spec.by)
        if isinstance(spec, SelectSpec) and spec.resolve_by is not None:
            keys.append(spec.resolve_by)
        for key in keys:
            if not is_valid_key(key):
                raise KeyDeclarationError(spec.model, key)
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
