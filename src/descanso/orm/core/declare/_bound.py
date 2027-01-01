"""Relationships bound to mappers by `Registry.configure()`."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from descanso.orm.core._key import Key, is_valid_key
from descanso.orm.core.declare.mapping import Mapper, Relationship
from descanso.orm.core.declare.paths import (
    CompositeRef,
    Each,
    JoinCondition,
    KeyRef,
    PathRef,
    Side,
    TupleRef,
)
from descanso.orm.core.errors import (
    ConditionError,
    MissingRelatedError,
    NestedTargetKeyError,
)


class RelatedModels(Protocol):
    """Related models already loaded by a loading plan."""

    def find(self, mapper: Mapper, key: Key, value: object) -> object | None:
        """Return the model by a value of its primary or unique key."""
        raise NotImplementedError

    def collection(
        self,
        mapper: Mapper,
        key: Key,
        value: object,
    ) -> Sequence[object]:
        """Return all models with the value of the key."""
        raise NotImplementedError


class KeyReader(Protocol):
    """Values of keys read from a model, see `PathRef.values()`."""

    def values(self, model: object) -> list[object]:
        raise NotImplementedError


@dataclass(frozen=True)
class BoundRelationship:
    """Relationship bound to mappers, its value is set at `path`."""

    path: tuple[str, ...]
    local: KeyReader
    target: Mapper
    target_key: Key

    def value(
        self,
        keys: Sequence[object],
        related: RelatedModels,
    ) -> object:
        """Return the value of the relationship by keys of a model.

        `keys` are values read by `local` from the model of the owner.
        """
        raise NotImplementedError

    def _model(self, related: RelatedModels, key: object) -> object:
        model = related.find(self.target, self.target_key, key)
        if model is None:
            raise MissingRelatedError(self.target.cls, self.target_key, key)
        return model


class ToOne(BoundRelationship):
    """``local.<field> == remote.<unique key>``: a model or None."""

    def value(
        self,
        keys: Sequence[object],
        related: RelatedModels,
    ) -> object:
        return self._model(related, keys[0]) if keys else None


class ByKeys(BoundRelationship):
    """``remote.<unique key>.in_(local.<keys>)``: models in order of keys."""

    def value(
        self,
        keys: Sequence[object],
        related: RelatedModels,
    ) -> object:
        return [self._model(related, key) for key in keys]


class ToMany(BoundRelationship):
    """Condition with another key of the target: all matching models."""

    def value(
        self,
        keys: Sequence[object],
        related: RelatedModels,
    ) -> object:
        return [
            item
            for key in keys
            for item in related.collection(self.target, self.target_key, key)
        ]


def bind_relationship(
    field: str,
    owner: Mapper,
    target: Mapper,
    relationship: Relationship,
) -> BoundRelationship:
    """Bind the relationship condition to the owner and target mappers.

    A condition with a primary or unique key of the target gives a model
    or models in order of keys, with another key all matching models.
    """
    condition = relationship.primaryjoin
    if not _has_valid_shape(condition):
        raise ConditionError(owner.cls, field, target.cls, condition)
    key = target_key(condition.remote)
    if key is None:
        raise NestedTargetKeyError(
            owner.cls, field, target.cls, condition.remote.field_path(),
        )
    if not _matches_keys(key, target):
        raise ConditionError(owner.cls, field, target.cls, condition)
    if not target.is_unique(key):
        kind: type[BoundRelationship] = ToMany
    elif condition.many:
        kind = ByKeys
    else:
        kind = ToOne
    local = condition.local
    reader: KeyReader = local
    if isinstance(key, tuple) and isinstance(local, PathRef):
        reader = TupleRef(local, key)
    return kind(tuple(field.split(".")), reader, target, key)


def target_key(remote: KeyRef) -> Key | None:
    """Return the key of the target, None if the path is nested."""
    if isinstance(remote, CompositeRef):
        return remote.names
    steps = remote.steps
    if len(steps) == 1 and isinstance(steps[0], str):
        return steps[0]
    return None


def _matches_keys(key: Key, target: Mapper) -> bool:
    """Whether fields of a declared composite key are in declared order.

    Other composite keys are not unique, they give collections.
    """
    if not isinstance(key, tuple):
        return True
    return all(
        declared == key
        for declared in target.unique_keys
        if isinstance(declared, tuple) and set(declared) == set(key)
    )


def _has_valid_shape(condition: JoinCondition) -> bool:
    local, remote = condition.local, condition.remote
    if local.side is not Side.LOCAL or remote.side is not Side.REMOTE:
        return False
    if isinstance(remote, CompositeRef) and not is_valid_key(remote.names):
        return False
    if isinstance(local, CompositeRef):
        return (
            not condition.many
            and is_valid_key(local.names)
            and isinstance(remote, CompositeRef)
            and len(local.names) == len(remote.names)
        )
    return (
        bool(local.steps)
        and isinstance(local.steps[0], str)
        and (condition.many or Each.EACH not in local.steps)
    )
