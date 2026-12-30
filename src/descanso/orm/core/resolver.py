"""Execution of loading plans through sources of a session."""

from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from typing import Protocol, TypeVar

from descanso.orm.core.assemble._plan import LoadingPlan
from descanso.orm.core.assemble.identity_map import IdentityMap
from descanso.orm.core.declare.mapping import Mapper
from descanso.orm.core.declare.registry import Registry
from descanso.orm.core.errors import (
    MissingSourceError,
    PrimaryKeySourceError,
    UnmappedTypeError,
)
from descanso.orm.core.fetch.source import PageReader, SourceSpec

_T = TypeVar("_T")


class SourceCall(Protocol):
    """Source bound to a client: calls its method with arguments."""

    @property
    def spec(self) -> SourceSpec[object]:
        raise NotImplementedError

    def call(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> object:
        raise NotImplementedError

    async def call_async(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> object:
        raise NotImplementedError


# sources loading models by a field: (model, field) -> (source, argument)
SourceIndex = Mapping[tuple[type, str], tuple[SourceCall, str]]


class BaseResolver:
    """Loading of models and their relationships through sources.

    `index` finds the source loading a model by a field. Loaded models are
    kept in `identity_map`.
    """

    def __init__(
        self,
        registry: Registry,
        identity_map: IdentityMap,
        index: SourceIndex,
    ) -> None:
        self.registry = registry
        self.identity_map = identity_map
        self._index = index

    def plan(
        self,
        model: type[_T],
        roots: Sequence[object],
    ) -> LoadingPlan[_T]:
        """Return the plan loading relationships of the models.

        Fails if a relationship of the model has no source.
        """
        check_sources(self.registry, [model], self._index)
        return LoadingPlan(self.registry, self.identity_map, model, roots)

    def _primary_source(
        self,
        model: type,
    ) -> tuple[SourceCall, str, Mapper]:
        """Return the source loading the model by primary key."""
        mapper = self.registry.mapper_for(model)
        if mapper is None:
            raise UnmappedTypeError(model)
        key = mapper.primary_key
        if (model, key) not in self._index:
            raise PrimaryKeySourceError(model, key)
        source, argument = self._index[model, key]
        return source, argument, mapper


def check_sources(
    registry: Registry,
    models: Sequence[type],
    index: Mapping[tuple[type, str], object],
) -> None:
    """Fail if a relationship of the models cannot be loaded."""
    for model in models:
        if registry.mapper_for(model) is None:
            raise UnmappedTypeError(model)
    for owner, relationship in registry.reachable(models):
        target = relationship.target
        if (target.cls, relationship.target_key) not in index:
            raise MissingSourceError(
                owner.cls,
                ".".join(relationship.path),
                target.cls,
                relationship.target_key,
            )


def readers_for_keys(
    source: SourceCall,
    argument: str,
    keys: Sequence[object],
) -> list[PageReader[object]]:
    """Return readers of all pages of every batch of keys."""
    spec = source.spec
    return [
        PageReader(spec, spec.signature.bind([], batch), paginate=True)
        for batch in spec.key_batches(argument, keys)
    ]


class Resolver(BaseResolver):
    """Resolver calling methods of sync clients."""

    def load(self, plan: LoadingPlan[_T]) -> list[_T]:
        """Request related models of the plan, return its root models.

        Call `plan.commit()` to store loaded models.
        """
        while (request := plan.next_request()) is not None:
            source, argument = self._index[request.mapper.cls, request.key]
            readers = readers_for_keys(source, argument, request.values)
            models = [
                model
                for reader in readers
                for _, page in self.pages(source, reader)
                for model in page
            ]
            plan.accept(request, models)
        return plan.result()

    def pages(
        self,
        source: SourceCall,
        reader: PageReader[object],
    ) -> Iterator[tuple[object, list[object]]]:
        """Yield responses and their models, the next page is lazy."""
        while (call := reader.next_call()) is not None:
            args, kwargs = call
            response = source.call(args, kwargs)
            yield response, reader.accept(response)

    def get(self, model: type[_T], key: object) -> _T | None:
        """Return the model by primary key, load it if it is unknown."""
        known = self.identity_map.find(model, key)
        if known is not None:
            return known
        source, argument, mapper = self._primary_source(model)
        found = [
            item
            for reader in readers_for_keys(source, argument, [key])
            for _, page in self.pages(source, reader)
            for item in page
            if mapper.identity(item) == key
        ]
        if not found:
            return None
        plan = self.plan(model, found[:1])
        result = self.load(plan)[0]
        plan.commit()
        return result


class AsyncResolver(BaseResolver):
    """Resolver calling methods of async clients."""

    async def load(self, plan: LoadingPlan[_T]) -> list[_T]:
        """Request related models of the plan, return its root models.

        Call `plan.commit()` to store loaded models.
        """
        while (request := plan.next_request()) is not None:
            source, argument = self._index[request.mapper.cls, request.key]
            models: list[object] = []
            for reader in readers_for_keys(source, argument, request.values):
                async for _, page in self.pages(source, reader):
                    models.extend(page)
            plan.accept(request, models)
        return plan.result()

    async def pages(
        self,
        source: SourceCall,
        reader: PageReader[object],
    ) -> AsyncIterator[tuple[object, list[object]]]:
        """Yield responses and their models, the next page is lazy."""
        while (call := reader.next_call()) is not None:
            args, kwargs = call
            response = await source.call_async(args, kwargs)
            yield response, reader.accept(response)

    async def get(self, model: type[_T], key: object) -> _T | None:
        """Return the model by primary key, load it if it is unknown."""
        known = self.identity_map.find(model, key)
        if known is not None:
            return known
        source, argument, mapper = self._primary_source(model)
        found: list[object] = []
        for reader in readers_for_keys(source, argument, [key]):
            async for _, page in self.pages(source, reader):
                found.extend(
                    item for item in page if mapper.identity(item) == key
                )
        if not found:
            return None
        plan = self.plan(model, found[:1])
        result = (await self.load(plan))[0]
        plan.commit()
        return result
