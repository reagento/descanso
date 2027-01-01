"""Plan of loading related models for one operation."""

from collections.abc import Mapping, Sequence
from typing import Generic, NamedTuple, TypeVar

from descanso.orm.core._access import write_path
from descanso.orm.core._key import Key
from descanso.orm.core.assemble._pending_changes import PendingChanges
from descanso.orm.core.assemble._queue import FetchQueue, FetchRequest
from descanso.orm.core.assemble.identity_map import IdentityMap
from descanso.orm.core.declare._bound import BoundRelationship, RelatedModels
from descanso.orm.core.declare.mapping import Mapper
from descanso.orm.core.declare.registry import Registry
from descanso.orm.core.errors import (
    LoadingOrderError,
    LoadingOrderProblem,
    UnexpectedDataError,
    UnmappedTypeError,
)

_T = TypeVar("_T")


class NewModel(NamedTuple):
    """New model and keys of its relationships read by `take()`."""

    model: object
    keys: list[tuple[BoundRelationship, list[object]]]


class LoadingPlan(RelatedModels, Generic[_T]):
    """Loading of relationships of root models for a single operation.

    Add root models with `add_roots()`. Related models are requested level
    by level for all models of the level at once: `next_level()` returns
    candidates of requests, `start()` turns a candidate into a request of
    values unknown at that moment. Give fetched models to `take()` and
    finish requests with `accept()` until there are no more levels, then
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
        self._identity_map = identity_map
        self._model = model
        self._mapper = mapper
        self._queue = FetchQueue()
        self._roots: list[object] = []
        self._new: list[NewModel] = []
        # taken models waiting for `include()`, by mapper and identity
        self._taken: dict[tuple[Mapper, int], NewModel] = {}
        self._transitions: dict[
            tuple[tuple[str, Key], object],
            Sequence[object],
        ] = {}

    def add_roots(self, models: Sequence[object]) -> None:
        """Add root models, `result()` returns them in this order."""
        self.include(self._mapper, self.take(self._mapper, models))
        self._roots.extend(models)

    def next_level(self) -> list[FetchRequest] | None:
        """Return candidates of requests of the next level, None if loaded.

        The next level is available after all requests of the current level
        are accepted. Candidates with one model and key are started one by
        one: a request may load models another candidate would request.
        """
        return self._queue.next_level()

    def start(self, candidate: FetchRequest) -> FetchRequest | None:
        """Return the request of unknown values or None if all are known."""
        return self._queue.start(candidate, self._is_known)

    def accept(
        self,
        request: FetchRequest,
        collections: Mapping[object, Sequence[object]],
        models: Sequence[object],
    ) -> None:
        """Finish the request.

        `collections` are primary keys of models for values of the request,
        they are complete collections unless the key is unique.
        `models` are new models returned by `take()` for the request, their
        relationships are loaded by next levels.
        """
        self._queue.check_pending(request)
        mapper = request.mapper
        self.include(mapper, models)
        if not mapper.is_unique(request.key):
            self._pending.add_collections(
                mapper.cls,
                request.key,
                {
                    value: collections.get(value, ())
                    for value in request.values
                },
            )
        self._queue.done(request)

    def take(self, mapper: Mapper, models: Sequence[object]) -> list[object]:
        """Store fetched models, return the new ones.

        A model with a known primary key is not new, its copy is dropped.
        New models are found by their unique keys too, a unique key of
        another known model is an error. Keys of relationships of new
        models are read at once. Pass new models to `include()` or
        `accept()` to load their relationships.
        """
        new = []
        for model in models:
            primary_key = mapper.identity(model)
            if self._pending.has_model(mapper.cls, primary_key):
                continue
            unique = mapper.unique_values(model)
            self._pending.add(mapper.cls, primary_key, model, unique)
            new.append(model)
        for model in new:
            self._taken[mapper, id(model)] = NewModel(model, [
                (relationship, relationship.local.values(model))
                for relationship in self._registry.relationships(mapper)
            ])
        return new

    def include(self, mapper: Mapper, models: Sequence[object]) -> None:
        """Load relationships of new models by next levels."""
        for model in models:
            new = self._taken.pop((mapper, id(model)))
            self._new.append(new)
            for relationship, keys in new.keys:
                self._queue.add(
                    relationship.target, relationship.target_key, keys,
                )

    def transition(
        self,
        select: tuple[str, Key],
        value: object,
    ) -> Sequence[object] | None:
        """Return keys found by a select for a value of a key.

        `select` is the name of the select and of the key. Keys are kept
        only by this plan.
        """
        return self._transitions.get((select, value))

    def add_transitions(
        self,
        select: tuple[str, Key],
        transitions: Mapping[object, Sequence[object]],
    ) -> None:
        """Store keys found by a select for values of a key in this plan."""
        for value, keys in transitions.items():
            self._transitions[select, value] = keys

    def result(self) -> list[_T]:
        """Set relationships of new models and return the root models.

        Values of all relationships are found before any of them is set.
        Root models are replaced with models of the identity map, which
        must be instances of classes of the replaced ones.
        """
        if not self._queue.is_empty():
            raise LoadingOrderError(LoadingOrderProblem.NOT_COMPLETE)
        values = [
            (new.model, relationship, relationship.value(keys, self))
            for new in self._new
            for relationship, keys in new.keys
        ]
        roots = [self._canonical(model) for model in self._roots]
        for model, relationship, value in values:
            write_path(model, relationship.path, value)
        return roots

    def commit(self) -> None:
        """Store new models and collections in the identity map."""
        self._pending.commit()

    def model(self, mapper: Mapper, primary_key: object) -> object | None:
        """Return the known or new model with the key, None if unknown."""
        return self._pending.find(mapper.cls, primary_key)

    def find(self, mapper: Mapper, key: Key, value: object) -> object | None:
        """Return the model by a value of its primary or unique key."""
        if key == mapper.primary_key:
            return self.model(mapper, value)
        primary_key = self._pending.find_unique(mapper.cls, key, value)
        return None if primary_key is None else self.model(mapper, primary_key)

    def primary_key(
        self,
        mapper: Mapper,
        key: Key,
        value: object,
    ) -> object | None:
        """Return the primary key of a known model by a value of its key.

        `key` is the primary or a unique key, None means the model is not
        loaded or not found yet.
        """
        if key != mapper.primary_key:
            return self._pending.find_unique(mapper.cls, key, value)
        return value if self._pending.has_model(mapper.cls, value) else None

    def is_absent(self, mapper: Mapper, key: Key, value: object) -> bool:
        """Whether ``get()`` found no model with the value of a unique key."""
        return self._identity_map.is_absent(mapper.cls, key, value)

    def collection(
        self,
        mapper: Mapper,
        key: Key,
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

    def _is_known(self, mapper: Mapper, key: Key, value: object) -> bool:
        if key == mapper.primary_key:
            return self._pending.has_model(mapper.cls, value)
        if mapper.is_unique(key):
            return (
                self.primary_key(mapper, key, value) is not None
                or self.is_absent(mapper, key, value)
            )
        return self._pending.collection(mapper.cls, key, value) is not None

    def _canonical(self, model: object) -> _T:
        """Return the model to use instead, it must keep the model type."""
        found = self._pending.find(self._model, self._mapper.identity(model))
        if found is None:
            raise LoadingOrderError(LoadingOrderProblem.NOT_COMPLETE, model)
        if not issubclass(type(found), type(model)):
            raise UnexpectedDataError(type(model), found)
        return found
