"""Relationships bound to mappers by `Registry.configure()`."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from descanso.orm.core.declare.mapping import Mapper, Relationship
from descanso.orm.core.declare.paths import Each, JoinCondition, PathRef, Side
from descanso.orm.core.errors import (
    ConditionError,
    MissingLoaderError,
    MissingRelatedError,
    NestedTargetKeyError,
)


class RelatedModels(Protocol):
    """Related models already loaded by a resolver call."""

    def model(self, mapper: Mapper, primary_key: object) -> object | None:
        raise NotImplementedError

    def collection(
        self,
        mapper: Mapper,
        key: str,
        value: object,
    ) -> Sequence[object]:
        """Return all models with the value of the loader key."""
        raise NotImplementedError


@dataclass(frozen=True)
class BoundRelationship:
    """Relationship bound to mappers, writes its value at `path`."""

    path: tuple[str, ...]
    local: PathRef
    target: Mapper
    target_key: str

    def value(self, record: object, related: RelatedModels) -> object:
        """Return the value of the relationship for a record of the owner."""
        raise NotImplementedError

    def _model(self, related: RelatedModels, key: object) -> object:
        model = related.model(self.target, key)
        if model is None:
            raise MissingRelatedError(self.target.cls, self.target_key, key)
        return model


class ToOne(BoundRelationship):
    """``local.<field> == remote.<primary key>``: a model or None."""

    def value(self, record: object, related: RelatedModels) -> object:
        keys = self.local.values(record)
        return self._model(related, keys[0]) if keys else None


class ByKeys(BoundRelationship):
    """``remote.<primary key>.in_(local.<keys>)``: models in order of keys."""

    def value(self, record: object, related: RelatedModels) -> object:
        keys = self.local.values(record)
        return [self._model(related, key) for key in keys]


class ToMany(BoundRelationship):
    """Condition with another key of the target: all matching models."""

    def value(self, record: object, related: RelatedModels) -> object:
        return [
            model
            for key in self.local.values(record)
            for model in related.collection(self.target, self.target_key, key)
        ]


def bind_relationship(
    field: str,
    owner: Mapper,
    target: Mapper,
    relationship: Relationship,
) -> BoundRelationship:
    """Bind the relationship condition to the owner and target mappers."""
    condition = relationship.primaryjoin
    if not _has_valid_shape(condition):
        raise ConditionError(owner.cls, field, target.cls, condition)
    remote_steps = condition.remote.steps
    key = remote_steps[0] if len(remote_steps) == 1 else None
    if not isinstance(key, str):
        raise NestedTargetKeyError(
            owner.cls, field, target.cls, condition.remote.field_path(),
        )
    if key not in target.loaders:
        raise MissingLoaderError(owner.cls, field, target.cls, key)
    if key != target.primary_key:
        kind: type[BoundRelationship] = ToMany
    elif condition.many:
        kind = ByKeys
    else:
        kind = ToOne
    return kind(tuple(field.split(".")), condition.local, target, key)


def _has_valid_shape(condition: JoinCondition) -> bool:
    local = condition.local
    return (
        local.side is Side.LOCAL
        and condition.remote.side is Side.REMOTE
        and bool(local.steps)
        and isinstance(local.steps[0], str)
        and (condition.many or Each.EACH not in local.steps)
    )
