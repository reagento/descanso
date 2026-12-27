from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from .errors import ConfigurationError, MissingRelatedError
from .execution import Steps
from .expressions import Column, ColumnRef, JoinCondition
from .type_hints import field_types

RelatedFinder = Callable[["Mapper", str, object], Sequence[object]]


class KeyLoader(Protocol):
    def fetch(self, keys: Sequence[object]) -> Steps[list[object]]:
        """Fetch raw items matching any of the keys."""
        raise NotImplementedError


@dataclass(frozen=True)
class Relationship:
    """Declaration of a model field filled with related models."""

    argument: type
    primaryjoin: Callable[[], JoinCondition]


def relationship(
    argument: type,
    primaryjoin: Callable[[], JoinCondition],
) -> Relationship:
    """Declare a related model and the condition to find it.

    `primaryjoin` is evaluated by `registry.configure()`, so it can refer to
    mappers declared later. The left side of `==` and the argument of `in_`
    belong to the model owning the relationship.
    """
    return Relationship(argument, primaryjoin)


class Mapper:
    """External mapping of a model: how to load it and its relationships."""

    def __init__(
        self,
        cls: type,
        *,
        primary_key: str,
        loaders: Mapping[str, KeyLoader],
        properties: Mapping[str, Relationship],
    ) -> None:
        self.cls = cls
        self.primary_key = primary_key
        self.loaders = loaders
        self.properties = properties
        self.c = Column(cls)

    def identity(self, raw: Mapping[str, object]) -> object:
        primary_key = raw[self.primary_key]
        if primary_key is None:
            message = f"{self.cls.__name__} without {self.primary_key}"
            raise TypeError(message)
        return primary_key

    def __repr__(self) -> str:
        return f"Mapper({self.cls.__name__})"


@dataclass(frozen=True)
class Join:
    """Configured relationship of a model field."""

    field: str
    local: ColumnRef
    target: Mapper
    target_key: str
    collection: bool

    def keys(self, raw: object) -> list[object]:
        return self.local.values(raw)

    def resolve(self, raw: object, find: RelatedFinder) -> object:
        """Return the field value using already loaded related models."""
        unique = self.target_key == self.target.primary_key
        found: list[object] = []
        for key in self.keys(raw):
            related = find(self.target, self.target_key, key)
            if unique and len(related) != 1:
                message = (
                    f"{self.target.cls.__name__} with "
                    f"{self.target_key}={key!r} is not found"
                )
                raise MissingRelatedError(message)
            found.extend(related)
        if self.collection:
            return found
        return found[0] if found else None


def make_join(
    field: str,
    owner: Mapper,
    target: Mapper,
    rel: Relationship,
) -> Join:
    if field not in (field_types(owner.cls) or {}):
        message = f"{owner.cls.__name__}.{field} is not a dataclass init field"
        raise ConfigurationError(message)
    condition = rel.primaryjoin()
    if condition.local.owner is not owner.cls:
        message = (
            f"{owner.cls.__name__}.{field}: local side {condition.local} "
            f"must belong to {owner.cls.__name__}"
        )
        raise ConfigurationError(message)
    remote = condition.remote
    if remote.owner is not target.cls or len(remote.path) != 1:
        message = (
            f"{owner.cls.__name__}.{field}: remote side {remote} must be "
            f"a field of {target.cls.__name__}"
        )
        raise ConfigurationError(message)
    (target_key,) = remote.path
    if not isinstance(target_key, str) or target_key not in target.loaders:
        message = f"{owner.cls.__name__}.{field}: no loader for {remote}"
        raise ConfigurationError(message)
    return Join(
        field=field,
        local=condition.local,
        target=target,
        target_key=target_key,
        collection=condition.collection or target_key != target.primary_key,
    )
