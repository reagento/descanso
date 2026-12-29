"""Execution of loading plans through client methods."""

from collections.abc import (
    Awaitable,
    Callable,
    Coroutine,
    Iterable,
    Mapping,
    Sequence,
)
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
    UnmappedTypeError,
    UnsupportedMethodError,
    UnsupportedModelError,
)
from descanso.orm.core.fetch.loader import Loader, PageReader
from descanso.orm.core.fetch.prepared import (
    PreparedMethod,
    PreparedResponse,
    RecordModelCheck,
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

    def _roots(
        self,
        method: PreparedMethod,
        prepared: Prepared,
    ) -> tuple[LoadingPlan[object], bool] | None:
        """Return the loading plan of root models and if the result is a list.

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

    def _method_for(self, loader: Loader) -> PreparedMethod:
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
        method = getattr(self._clients[cls], name)
        if not isinstance(method, PreparedMethod):
            raise UnsupportedMethodError(loader.method)
        return method


def check_model(
    method: PreparedMethod,
    prepared: Prepared,
    model: type,
) -> None:
    """Fail before plan if the response cannot create the models."""
    if not isinstance(prepared, RecordModelCheck):
        return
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

    def complete(
        self,
        method: PreparedMethod,
        prepared: Prepared,
        call_next: Callable[[Prepared], object],
    ) -> object:
        """Middleware completing the response of the method.

        Mapped results are created with their relationships, other results
        are created by `call_next`.
        """
        roots = self._roots(method, prepared)
        if roots is None:
            return call_next(prepared)
        plan, many = roots
        models = self._complete(plan)
        return models if many else models[0]

    def get(self, model: type[_T], key: object) -> _T | None:
        """Return the model by primary key, load it if it is unknown."""
        known = self.identity_map.find(model, key)
        if known is not None:
            return known
        mapper, loader = self._primary_loader(model)
        records = self._read(loader.readers_for_keys([key]), model)
        models = self._complete(self._plan(model, records))
        return model_with_key(mapper, models, records, key)

    def _complete(self, plan: LoadingPlan[_T]) -> list[_T]:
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
            method = self._method_for(reader.loader)
            while (call := reader.next_call()) is not None:
                args, kwargs = call
                prepared = self.prepare(method, args, kwargs)
                check_model(method, prepared, model)
                reader.accept(prepared)
            records.extend(reader.records)
        return records

    def prepare(
        self,
        method: PreparedMethod,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> Prepared:
        """Request data with the method, async methods are rejected."""
        prepared = method.prepare(*args, **kwargs)
        if isinstance(prepared, Awaitable):
            if isinstance(prepared, Coroutine):
                prepared.close()
            raise AsyncMethodError(method)
        return prepared


class AsyncResolver(BaseResolver):
    """Resolver calling methods of async clients, sync ones are allowed."""

    async def complete(
        self,
        method: PreparedMethod,
        prepared: Prepared,
        call_next: Callable[[Prepared], Awaitable[object]],
    ) -> object:
        """Middleware completing the response of the method.

        Mapped results are created with their relationships, other results
        are created by `call_next`.
        """
        roots = self._roots(method, prepared)
        if roots is None:
            return await call_next(prepared)
        plan, many = roots
        models = await self._complete(plan)
        return models if many else models[0]

    async def get(self, model: type[_T], key: object) -> _T | None:
        """Return the model by primary key, load it if it is unknown."""
        known = self.identity_map.find(model, key)
        if known is not None:
            return known
        mapper, loader = self._primary_loader(model)
        records = await self._read(
            loader.readers_for_keys([key]),
            model,
        )
        models = await self._complete(self._plan(model, records))
        return model_with_key(mapper, models, records, key)

    async def _complete(self, plan: LoadingPlan[_T]) -> list[_T]:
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
            method = self._method_for(reader.loader)
            while (call := reader.next_call()) is not None:
                args, kwargs = call
                prepared = await self.prepare(method, args, kwargs)
                check_model(method, prepared, model)
                reader.accept(prepared)
            records.extend(reader.records)
        return records

    async def prepare(
        self,
        method: PreparedMethod,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> Prepared:
        """Request data with the method, it may be sync or async."""
        prepared = method.prepare(*args, **kwargs)
        if isinstance(prepared, Awaitable):
            return await prepared
        return prepared
