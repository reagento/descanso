"""Errors of relationship loading.

Every error keeps the data describing the problem in its fields.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from descanso.orm.core.declare.paths import JoinCondition


class OrmError(Exception):
    """Base error of relationship loading."""


class ConfigurationError(OrmError):
    """Mappers or sources describe an impossible loading scheme."""


@dataclass(eq=False)
class AlreadyMappedError(ConfigurationError):
    model: type

    def __str__(self) -> str:
        return f"{self.model.__name__} is already mapped"


@dataclass(eq=False)
class NotConfiguredError(ConfigurationError):
    def __str__(self) -> str:
        return "Call registry.configure() first"


@dataclass(eq=False)
class RelationshipError(ConfigurationError):
    """Invalid relationship `owner.field` targeting `target.key`."""

    owner: type
    field: str
    target: type
    key: str

    def _relationship(self) -> str:
        return (
            f"{self.owner.__name__}.{self.field}: "
            f"{self.target.__name__}.{self.key}"
        )


class UnmappedTargetError(RelationshipError):
    def __str__(self) -> str:
        return f"{self._relationship()} is not mapped"


class NestedTargetKeyError(RelationshipError):
    def __str__(self) -> str:
        return f"{self._relationship()} must be a single field"


class MissingSourceError(RelationshipError):
    """No source of the session loads the target by the key."""

    def __str__(self) -> str:
        return f"{self._relationship()} has no source with `by`"


@dataclass(eq=False)
class PrimaryKeySourceError(ConfigurationError):
    """No source of the session loads the model by primary key."""

    model: type
    key: str

    def __str__(self) -> str:
        return (
            f"{self.model.__name__} has no source with `by` "
            f"for primary key {self.key!r}"
        )


@dataclass(eq=False)
class ConditionError(ConfigurationError):
    """Condition of `owner.field` is not ``local.<field> == remote.<key>``
    or ``remote.<key>.in_(local.<field>)``.
    """

    owner: type
    field: str
    target: type
    condition: "JoinCondition"

    def __str__(self) -> str:
        return (
            f"{self.owner.__name__}.{self.field}: expected "
            "`local.<field> == remote.<key>` or "
            f"`remote.<key>.in_(local.<field>)`, got {self.condition} "
            f"for {self.target.__name__}"
        )


@dataclass(eq=False)
class RelationshipCycleError(ConfigurationError):
    models: Sequence[type]

    def __str__(self) -> str:
        cycle = " -> ".join(model.__name__ for model in self.models)
        return f"Relationship cycle: {cycle}"


@dataclass(eq=False)
class NonPositiveLimitError(ConfigurationError):
    name: str
    value: int

    def __str__(self) -> str:
        return f"{self.name} must be positive, got {self.value}"


@dataclass(eq=False)
class ClientNotFoundError(ConfigurationError):
    """No single registered client owns the method.

    `candidates` are registered classes containing the method.
    """

    method: object
    candidates: Sequence[type]

    def __str__(self) -> str:
        names = ", ".join(cls.__name__ for cls in self.candidates) or "none"
        return (
            f"Expected one registered client class with {self.method}, "
            f"found: {names}"
        )


@dataclass(eq=False)
class UnknownArgumentError(ConfigurationError):
    """`by` of a source names an argument the method does not have."""

    source: str
    argument: str

    def __str__(self) -> str:
        return f"Source {self.source} has no argument {self.argument!r}"


@dataclass(eq=False)
class DuplicateSourceError(ConfigurationError):
    """Several sources load the same model by the same field."""

    model: type
    field: str

    def __str__(self) -> str:
        return (
            f"Several sources load {self.model.__name__} by {self.field!r}"
        )


@dataclass(eq=False)
class DuplicateArgumentError(ConfigurationError):
    """`build_kwargs` returns an argument passed to the method directly."""

    source: str
    argument: str

    def __str__(self) -> str:
        return (
            f"Source {self.source}: build_kwargs returns {self.argument!r} "
            "passed directly"
        )


@dataclass(eq=False)
class EachInPathError(ConfigurationError):
    """`each()` is used in a path leading to a single place."""

    owner: str
    path: str

    def __str__(self) -> str:
        return f"{self.owner}: each() is not allowed in {self.path}"


@dataclass(eq=False)
class MissingStepError(ConfigurationError):
    """No source or select loads the model by the last key of the chain."""

    source: str
    model: type
    keys: Sequence[str]

    def __str__(self) -> str:
        name = self.model.__name__
        chain = " → ".join(f"{name}.{key}" for key in self.keys)
        return f"Select {self.source}: no source with `by` for {chain}"


@dataclass(eq=False)
class StepCycleError(ConfigurationError):
    """Selects resolve keys of the model in a cycle."""

    model: type
    keys: Sequence[str]

    def __str__(self) -> str:
        name = self.model.__name__
        cycle = " → ".join(f"{name}.{key}" for key in self.keys)
        return f"Select cycle: {cycle}"


class DataError(OrmError):
    """Data returned by a source do not match the mapping."""


@dataclass(eq=False)
class UnexpectedDataError(DataError):
    expected: type
    value: object

    def __str__(self) -> str:
        return (
            f"Expected {self.expected.__name__}, "
            f"got {type(self.value).__name__}"
        )


@dataclass(eq=False)
class ResponsePathError(DataError):
    """`path` of a source does not lead to models in a response.

    `step` is the first name which cannot be read.
    """

    source: str
    path: Sequence[str]
    step: str

    def __str__(self) -> str:
        path = ".".join(("field", *self.path))
        return f"Source {self.source}: cannot read {self.step!r} of {path}"


@dataclass(eq=False)
class UnexpectedValueError(DataError):
    """`path` in a response of a source leads to a value of another type."""

    source: str
    path: Sequence[str]
    expected: type
    value: object

    def __str__(self) -> str:
        path = ".".join(("field", *self.path))
        return (
            f"Source {self.source}: expected {self.expected.__name__} "
            f"at {path}, got {type(self.value).__name__}"
        )


@dataclass(eq=False)
class MissingFieldError(DataError):
    """Model has no value of its primary key or of a key of a source."""

    model: type
    field: str

    def __str__(self) -> str:
        return f"{self.model.__name__} has no value of {self.field!r}"


@dataclass(eq=False)
class MissingRelatedError(DataError):
    """Related model with the key is not returned by its source."""

    model: type
    key: str
    value: object

    def __str__(self) -> str:
        return (
            f"{self.model.__name__} with {self.key}={self.value!r} "
            "is not found"
        )


@dataclass(eq=False)
class GroupingError(DataError):
    """Results of a source or select cannot be matched with keys.

    Use `single()`, `group_by` or return models with the key field.
    """

    source: str
    key: str

    def __str__(self) -> str:
        return (
            f"Source {self.source}: results cannot be grouped by {self.key!r}"
        )


@dataclass(eq=False)
class OneResultError(DataError):
    """`one()` got another number of models than one."""

    source: str
    count: int

    def __str__(self) -> str:
        return f"Source {self.source} returned {self.count} models, not one"


class IncompletePageError(DataError):
    """Pages of a selection end before all its items are received."""


@dataclass(eq=False)
class EmptyPageError(IncompletePageError):
    offset: int
    total: int

    def __str__(self) -> str:
        return f"Empty page at offset {self.offset} of {self.total} items"


@dataclass(eq=False)
class RepeatedPageError(IncompletePageError):
    params: Mapping[str, object]

    def __str__(self) -> str:
        return f"Page {dict(self.params)} is requested again"


class LoadingOrderProblem(Enum):
    """Ways to violate the protocol of a loading plan."""

    NOT_PENDING = "the request is not pending"
    LEVEL_NOT_ACCEPTED = "requests of the current level are not accepted"
    NOT_COMPLETE = "loading is not complete"
    COLLECTION_NOT_LOADED = "the collection is not loaded"


@dataclass(eq=False)
class LoadingOrderError(OrmError, RuntimeError):
    """Methods of a loading plan are called in a wrong order.

    `subject` is the request or collection the problem relates to.
    """

    problem: LoadingOrderProblem
    subject: object = None

    def __str__(self) -> str:
        if self.subject is None:
            return f"Loading order violated: {self.problem.value}"
        return (
            f"Loading order violated: {self.problem.value} ({self.subject})"
        )


@dataclass(eq=False)
class UnmappedTypeError(OrmError, TypeError):
    type_: object

    def __str__(self) -> str:
        return f"{self.type_} is not a mapped model"


@dataclass(eq=False)
class VariadicArgumentsError(OrmError, TypeError):
    argument: str

    def __str__(self) -> str:
        return f"*{self.argument} cannot be passed to a source"


@dataclass(eq=False)
class AsyncMethodError(OrmError, TypeError):
    """Async client method is called by a sync session."""

    method: object

    def __str__(self) -> str:
        return f"{self.method} is async, use AsyncSession"
