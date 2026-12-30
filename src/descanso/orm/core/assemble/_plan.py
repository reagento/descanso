"""Plan of loading related models for one operation."""

from collections.abc import Mapping, Sequence
from typing import Generic, TypeVar

from descanso.orm.core._access import write_path
from descanso.orm.core.assemble._pending_changes import PendingChanges
from descanso.orm.core.assemble._queue import FetchQueue, FetchRequest
from descanso.orm.core.assemble.identity_map import IdentityMap
from descanso.orm.core.declare._bound import RelatedModels
from descanso.orm.core.declare.mapping import Mapper
from descanso.orm.core.declare.registry import Registry
from descanso.orm.core.errors import (
    LoadingOrderError,
    LoadingOrderProblem,
    UnexpectedDataError,
    UnmappedTypeError,
)

_T = TypeVar("_T")


class LoadingPlan(RelatedModels, Generic[_T]):
    """Loading of relationships of root models for a single operation.

    Add root models with `add_roots()`. Related models are requested level
    by level for all models of the level at once: execute requests
    returned by `next_request()`, pass fetched models to `take()` and
    finish requests with `accept()` until there are no more requests, then
    get the root models with `result()` and store new models with
    `commit()`. A model stored in the identity map is used instead of a new
    one with the same primary key, among new ones the first is used. After
    any exception the plan must be discarded.
    """

    def __init__(
        self,
        registry: Registry,
        identity_map: IdentityMap,
        model: type[_T],
    ) -> None:
        """Root models are models of the mapped `model`."""
        mapper = registry.mapper_for(model)
        if mapper is None:
            raise UnmappedTypeError(model)
        self._registry = registry
        self._pending = PendingChanges(identity_map)
        self._model = model
        self._mapper = mapper
        self._queue = FetchQueue()
        self._roots: list[object] = []
        self._new: list[tuple[Mapper, object]] = []

    def add_roots(self, models: Sequence[object]) -> None:
        self._add_models(self._mapper, models)
        self._roots.extend(models)

    def next_request(self) -> FetchRequest | None:
        """Return the next request of unknown models or None if loaded.

        Requests of the next level are available after all requests of
        the current level are accepted.
        """
        return self._queue.next_request(self._is_known)

    def accept(
        self,
        request: FetchRequest,
        collections: Mapping[object, Sequence[object]],
        *,
        shared: bool = True,
    ) -> None:
        """Finish the request, give fetched models to `take()` first.

        `collections` are primary keys of models for values of the request,
        they are complete collections unless the key is the primary key.
        Only `shared` collections are committed.
        """
        self._queue.check_pending(request)
        mapper = request.mapper
        if request.key != mapper.primary_key:
            self._pending.add_collections(
                mapper.cls,
                request.key,
                {
                    value: collections.get(value, ())
                    for value in request.values
                },
                shared=shared,
            )
        self._queue.done(request)

    def take(self, mapper: Mapper, models: Sequence[object]) -> None:
        """Take models fetched while a request is resolved."""
        self._add_models(mapper, models)

    def transition(
        self,
        select: tuple[str, str],
        value: object,
    ) -> Sequence[object] | None:
        """Return keys found by a select for a value of a key.

        `select` is the name of the select and of the key.
        """
        return self._pending.transition(select, value)

    def add_transitions(
        self,
        select: tuple[str, str],
        transitions: Mapping[object, Sequence[object]],
        *,
        shared: bool,
    ) -> None:
        """Store complete transitions, `shared` ones are committed."""
        self._pending.add_transitions(select, transitions, shared=shared)

    def has_new_models(self) -> bool:
        return bool(self._new)

    def result(self) -> list[_T]:
        """Set relationships of new models and return the root models.

        Values of all relationships are found before any of them is set.
        Root models are replaced with models of the identity map, which
        must be instances of classes of the replaced ones.
        """
        if not self._queue.is_empty():
            raise LoadingOrderError(LoadingOrderProblem.NOT_COMPLETE)
        values = [
            (model, relationship, relationship.value(model, self))
            for mapper, model in self._new
            for relationship in self._registry.relationships(mapper)
        ]
        roots = [self._canonical(model) for model in self._roots]
        for model, relationship, value in values:
            write_path(model, relationship.path, value)
        return roots

    def commit(self) -> None:
        """Store new models and collections in the identity map."""
        self._pending.commit()

    def model(self, mapper: Mapper, primary_key: object) -> object | None:
        return self._pending.find(mapper.cls, primary_key)

    def collection(
        self,
        mapper: Mapper,
        key: str,
        value: object,
    ) -> list[object]:
        primary_keys = self._pending.collection(mapper.cls, key, value)
        if primary_keys is None:
            raise LoadingOrderError(
                LoadingOrderProblem.COLLECTION_NOT_LOADED,
                (mapper, key, value),
            )
        return [
            model
            for primary_key in primary_keys
            if (model := self.model(mapper, primary_key)) is not None
        ]

    def _add_models(self, mapper: Mapper, models: Sequence[object]) -> None:
        """Store new models and queue keys of their relationships."""
        for model in models:
            primary_key = mapper.identity(model)
            if not self._pending.add(mapper.cls, primary_key, model):
                continue
            self._new.append((mapper, model))
            for relationship in self._registry.relationships(mapper):
                self._queue.add(
                    relationship.target,
                    relationship.target_key,
                    relationship.local.values(model),
                )

    def _is_known(self, mapper: Mapper, key: str, value: object) -> bool:
        if key == mapper.primary_key:
            return self._pending.has_model(mapper.cls, value)
        return self._pending.collection(mapper.cls, key, value) is not None

    def _canonical(self, model: object) -> _T:
        """Return the model to use instead, it must keep the model type."""
        found = self._pending.find(self._model, self._mapper.identity(model))
        if found is None:
            raise LoadingOrderError(LoadingOrderProblem.NOT_COMPLETE, model)
        if not issubclass(type(found), type(model)):
            raise UnexpectedDataError(type(model), found)
        return found
