"""Execution of loading plans through client methods.

`LoadRelationships` and `AsyncLoadRelationships` are middleware creating
the result of a prepared response together with its related models.
"""

from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from inspect import getattr_static
from typing import TypeVar, get_args, get_origin

from descanso.orm.core._records import FetchedRecord, as_list, fetched_records
from descanso.orm.core.assemble._plan import LoadingPlan
from descanso.orm.core.assemble.identity_map import IdentityMap
from descanso.orm.core.declare.mapping import Mapper
from descanso.orm.core.declare.registry import Registry
from descanso.orm.core.errors import (
    AsyncMethodError,
    ClientNotFoundError,
    PrimaryKeyLoaderError,
    SyncMethodError,
    UnmappedTypeError,
    UnsupportedMethodError,
    UnsupportedModelError,
)
from descanso.orm.core.fetch.loader import Loader, PageReader
from descanso.orm.core.fetch.prepared import (
    AsyncPreparedMethod,
    PreparedMethod,
    PreparedResponse,
)

_T = TypeVar("_T")

Prepared = PreparedResponse[object]


class BaseResolver:
    """Loading of models and their relationships through clients.

    `clients` are client instances keyed by client classes owning loader
    methods. Loaded models are kept in `identity_map`.
    """

    def __init__(
        self,
        registry: Registry,
        clients: Mapping[type, object],
        identity_map: IdentityMap,
    ) -> None:
        self.registry = registry
        self.identity_map = identity_map
        self._clients = dict(clients)

    def client(self, cls: type) -> object:
        """Return the client registered for the class."""
        if cls not in self._clients:
            raise ClientNotFoundError(None, cls, [])
        return self._clients[cls]

    def roots(
        self,
        method: object,
        prepared: Prepared,
    ) -> tuple[LoadingPlan[object], bool] | None:
        """Return the loading plan of root models and if it is a list.

        Returns None if the result is not mapped.
        """
        mapping = self._mapping_of(prepared.result_type)
        if mapping is None:
            return None
        mapper, many = mapping
        check_model(method, prepared, mapper.cls)
        items = as_list(prepared.data) if many else [prepared.data]
        records = fetched_records(items, prepared)
        return self._plan(mapper.cls, records), many

    def _plan(
        self,
        model: type[_T],
        records: Sequence[FetchedRecord],
    ) -> LoadingPlan[_T]:
        return LoadingPlan(self.registry, self.identity_map, model, records)

    def _mapping_of(self, type_: object) -> tuple[Mapper, bool] | None:
        """Return the mapper of a model or a list of models."""
        arguments = get_args(type_)
        many = get_origin(type_) is list and len(arguments) == 1
        mapper = self.registry.mapper_for(arguments[0] if many else type_)
        return None if mapper is None else (mapper, many)

    def _primary_loader(self, model: type) -> tuple[Mapper, Loader]:
        mapper = self.registry.mapper_for(model)
        if mapper is None:
            raise UnmappedTypeError(model)
        loader = mapper.loaders.get(mapper.primary_key)
        if loader is None:
            raise PrimaryKeyLoaderError(model, mapper.primary_key)
        return mapper, loader

    def _bound_method(self, loader: Loader) -> object:
        """Return the loader method bound to its client."""
        classes = list(self._clients) if loader.client is None else [
            loader.client,
        ]
        owners = [
            (cls, name)
            for cls in classes
            if cls in self._clients
            and (name := loader.attribute_in(cls)) is not None
            # the instance may override the method
            and getattr_static(self._clients[cls], name, None) is loader.method
        ]
        if len(owners) != 1:
            raise ClientNotFoundError(
                loader.method,
                loader.client,
                [cls for cls, _ in owners],
            )
        cls, name = owners[0]
        return getattr(self._clients[cls], name)


def check_model(method: object, prepared: Prepared, model: type) -> None:
    """Fail before loading if the response cannot create the models."""
    if not prepared.can_complete_record(model):
        raise UnsupportedModelError(method, model)


def model_with_key(
    mapper: Mapper,
    models: Sequence[_T],
    records: Sequence[FetchedRecord],
    key: object,
) -> _T | None:
    """Return the model of the record with the primary key."""
    for model, record in zip(models, records, strict=True):
        if mapper.identity(record.data) == key:
            return model
    return None


class Resolver(BaseResolver):
    """Resolver calling methods of sync clients."""

    def method(self, attribute: object) -> PreparedMethod | None:
        """Return the attribute of a client if it is a usable method.

        Async methods are rejected, None is returned for other attributes.
        """
        if isinstance(attribute, PreparedMethod):
            return attribute
        if isinstance(attribute, AsyncPreparedMethod):
            raise AsyncMethodError(attribute)
        return None

    def prepare(
        self,
        method: PreparedMethod,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> Prepared:
        """Request data with the method."""
        return method.prepare(*args, **kwargs)

    def get(self, model: type[_T], key: object) -> _T | None:
        """Return the model by primary key, load it if it is unknown."""
        known = self.identity_map.find(model, key)
        if known is not None:
            return known
        mapper, loader = self._primary_loader(model)
        records = self._read(loader.readers_for_keys([key]), model)
        models = self.load(self._plan(model, records))
        return model_with_key(mapper, models, records, key)

    def load(self, plan: LoadingPlan[_T]) -> list[_T]:
        """Request related models of the plan, return its models."""
        while (request := plan.next_request()) is not None:
            loader = request.mapper.loaders[request.key]
            readers = loader.readers_for_keys(request.values)
            plan.accept(request, self._read(readers, request.mapper.cls))
        return plan.result()

    def _read(
        self,
        readers: Iterable[PageReader],
        model: type,
    ) -> list[FetchedRecord]:
        """Return records of all pages, their responses create the model."""
        records: list[FetchedRecord] = []
        for reader in readers:
            method = self._loader_method(reader.loader)
            while (call := reader.next_call()) is not None:
                args, kwargs = call
                prepared = self.prepare(method, args, kwargs)
                check_model(method, prepared, model)
                reader.accept(prepared)
            records.extend(reader.records)
        return records

    def _loader_method(self, loader: Loader) -> PreparedMethod:
        method = self.method(self._bound_method(loader))
        if method is None:
            raise UnsupportedMethodError(loader.method)
        return method


class AsyncResolver(BaseResolver):
    """Resolver calling methods of async clients."""

    def method(self, attribute: object) -> AsyncPreparedMethod | None:
        """Return the attribute of a client if it is a usable method.

        Sync methods are rejected, None is returned for other attributes.
        """
        if isinstance(attribute, AsyncPreparedMethod):
            return attribute
        if isinstance(attribute, PreparedMethod):
            raise SyncMethodError(attribute)
        return None

    async def prepare(
        self,
        method: AsyncPreparedMethod,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> Prepared:
        """Request data with the method."""
        return await method.prepare_async(*args, **kwargs)

    async def get(self, model: type[_T], key: object) -> _T | None:
        """Return the model by primary key, load it if it is unknown."""
        known = self.identity_map.find(model, key)
        if known is not None:
            return known
        mapper, loader = self._primary_loader(model)
        records = await self._read(loader.readers_for_keys([key]), model)
        models = await self.load(self._plan(model, records))
        return model_with_key(mapper, models, records, key)

    async def load(self, plan: LoadingPlan[_T]) -> list[_T]:
        """Request related models of the plan, return its models."""
        while (request := plan.next_request()) is not None:
            loader = request.mapper.loaders[request.key]
            readers = loader.readers_for_keys(request.values)
            records = await self._read(readers, request.mapper.cls)
            plan.accept(request, records)
        return plan.result()

    async def _read(
        self,
        readers: Iterable[PageReader],
        model: type,
    ) -> list[FetchedRecord]:
        """Return records of all pages, their responses create the model."""
        records: list[FetchedRecord] = []
        for reader in readers:
            method = self._loader_method(reader.loader)
            while (call := reader.next_call()) is not None:
                args, kwargs = call
                prepared = await self.prepare(method, args, kwargs)
                check_model(method, prepared, model)
                reader.accept(prepared)
            records.extend(reader.records)
        return records

    def _loader_method(self, loader: Loader) -> AsyncPreparedMethod:
        method = self.method(self._bound_method(loader))
        if method is None:
            raise UnsupportedMethodError(loader.method)
        return method


@dataclass(frozen=True, slots=True)
class LoadRelationships:
    """Middleware creating a mapped result with its related models.

    It wraps the step creating the result of a prepared response, other
    results are created by `call_next`. `method` is the called method.
    """

    resolver: Resolver
    method: object

    def __call__(
        self,
        prepared: Prepared,
        call_next: Callable[[Prepared], object],
    ) -> object:
        roots = self.resolver.roots(self.method, prepared)
        if roots is None:
            return call_next(prepared)
        plan, many = roots
        models = self.resolver.load(plan)
        return models if many else models[0]


@dataclass(frozen=True, slots=True)
class AsyncLoadRelationships:
    """Async version of `LoadRelationships`."""

    resolver: AsyncResolver
    method: object

    async def __call__(
        self,
        prepared: Prepared,
        call_next: Callable[[Prepared], Awaitable[object]],
    ) -> object:
        roots = self.resolver.roots(self.method, prepared)
        if roots is None:
            return await call_next(prepared)
        plan, many = roots
        models = await self.resolver.load(plan)
        return models if many else models[0]
