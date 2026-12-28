"""Plan of loading related models for one call."""

from collections.abc import Sequence
from typing import Generic, TypeVar

from descanso.orm.core._records import FetchedRecord, with_value
from descanso.orm.core.assemble._pending_changes import PendingChanges
from descanso.orm.core.assemble._queue import FetchQueue, FetchRequest
from descanso.orm.core.assemble.identity_map import IdentityMap
from descanso.orm.core.declare._bound import RelatedModels
from descanso.orm.core.declare.mapping import Mapper
from descanso.orm.core.declare.registry import Registry
from descanso.orm.core.errors import (
    LoadingOrderError,
    LoadingOrderProblem,
    UnmappedTypeError,
)

_T = TypeVar("_T")


class LoadingPlan(RelatedModels, Generic[_T]):
    """Loading of relationships of root models for a single call.

    Related records are requested level by level for all models of the
    level at once: execute requests returned by `next_request()` and pass
    fetched records to `accept()` until there are no more requests, then
    get models with `result()`. Every model is created by the response of
    its first record. The identity map is updated only after success,
    after any exception the plan must be discarded.
    """

    def __init__(
        self,
        registry: Registry,
        identity_map: IdentityMap,
        model: type[_T],
        records: Sequence[FetchedRecord],
    ) -> None:
        """`records` are root models of the mapped `model`."""
        mapper = registry.mapper_for(model)
        if mapper is None:
            raise UnmappedTypeError(model)
        self._registry = registry
        self._pending = PendingChanges(identity_map)
        self._model = model
        self._mapper = mapper
        self._queue = FetchQueue()
        self._roots = records
        self._add_records(mapper, records)

    def next_request(self) -> FetchRequest | None:
        """Return the next request of unknown models or None if loaded.

        Requests of the next level are available after all requests of
        the current level are accepted.
        """
        return self._queue.next_request(self._is_known)

    def accept(
        self,
        request: FetchRequest,
        records: Sequence[FetchedRecord],
    ) -> None:
        """Take all records fetched for the request."""
        self._queue.check_pending(request)
        mapper = request.mapper
        if request.key != mapper.primary_key:
            members = [
                (
                    mapper.value(record.data, request.key),
                    mapper.identity(record.data),
                )
                for record in records
            ]
            self._pending.add_collections(
                mapper.cls, request.key, request.values, members,
            )
        self._add_records(mapper, records)
        self._queue.done(request)

    def result(self) -> list[_T]:
        """Return root models and store new models in the identity map."""
        if not self._queue.is_empty():
            raise LoadingOrderError(LoadingOrderProblem.NOT_COMPLETE)
        models = [
            self._build(self._mapper, self._model, record)
            for record in self._roots
        ]
        self._pending.commit()
        return models

    def model(self, mapper: Mapper, primary_key: object) -> object | None:
        known = self._pending.find(mapper.cls, primary_key)
        if known is not None:
            return known
        record = self._pending.record(mapper.cls, primary_key)
        if record is None:
            return None
        return self._build(mapper, mapper.cls, record)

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

    def _add_records(
        self,
        mapper: Mapper,
        records: Sequence[FetchedRecord],
    ) -> None:
        """Store records of new models and queue keys of their relations."""
        for record in records:
            primary_key = mapper.identity(record.data)
            if self._pending.add_record(mapper.cls, primary_key, record):
                for relationship in self._registry.relationships(mapper):
                    self._queue.add(
                        relationship.target,
                        relationship.target_key,
                        relationship.local.values(record.data),
                    )

    def _is_known(self, mapper: Mapper, key: str, value: object) -> bool:
        if key == mapper.primary_key:
            return self._pending.has_model(mapper.cls, value)
        return self._pending.collection(mapper.cls, key, value) is not None

    def _build(
        self,
        mapper: Mapper,
        model: type[_T],
        record: FetchedRecord,
    ) -> _T:
        primary_key = mapper.identity(record.data)
        known = self._pending.find(model, primary_key)
        if known is not None:
            return known
        prepared = record.data
        for relationship in self._registry.relationships(mapper):
            value = relationship.value(record.data, self)
            prepared = with_value(prepared, relationship.path, value)
        if prepared is record.data:  # the source gets a copy of its record
            prepared = dict(prepared)
        instance = record.finish(prepared, model)
        self._pending.add(model, primary_key, instance)
        return instance
