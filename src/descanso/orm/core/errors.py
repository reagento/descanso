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
    """Mappers or loaders describe an impossible loading scheme."""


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


class MissingLoaderError(RelationshipError):
    def __str__(self) -> str:
        return f"{self._relationship()} has no loader"


@dataclass(eq=False)
class PrimaryKeyLoaderError(ConfigurationError):
    """Model has no loader by primary key to get it by key."""

    model: type
    key: str

    def __str__(self) -> str:
        return (
            f"{self.model.__name__} has no loader by primary key {self.key!r}"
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
class KeyArgumentError(ConfigurationError):
    """Loader without a key argument is used to fetch models by keys."""

    method: object

    def __str__(self) -> str:
        return f"Loader of {self.method} has no argument receiving keys"


@dataclass(eq=False)
class ClientNotFoundError(ConfigurationError):
    """No single registered client can call the method.

    `candidates` are registered classes containing the method, empty if
    `client` is set but not registered or has no such method. `method` is
    None if a client is requested by class.
    """

    method: object
    client: type | None
    candidates: Sequence[type]

    def __str__(self) -> str:
        if self.client is not None:
            name = self.client.__name__
            if self.method is None:
                return f"Client {name} is not registered"
            return f"Client {name} is not registered or has no {self.method}"
        names = ", ".join(cls.__name__ for cls in self.candidates) or "none"
        return (
            f"Expected one registered client class with {self.method}, "
            f"found: {names}. Pass `client=` to the loader"
        )


@dataclass(eq=False)
class UnsupportedMethodError(ConfigurationError):
    """Method does not return prepared responses.

    Use methods created by Descanso builders or by `many`.
    """

    method: object

    def __str__(self) -> str:
        return f"{self.method} does not support prepared responses"


@dataclass(eq=False)
class UnsupportedModelError(ConfigurationError):
    """Response of the method cannot create models of the class.

    For example, a Descanso method has no response body loader.
    """

    method: object
    model: type

    def __str__(self) -> str:
        return f"{self.method} cannot create {self.model.__name__}"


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
class MissingFieldError(DataError):
    """Record of the model has no value of the primary or loader key."""

    model: type
    field: str

    def __str__(self) -> str:
        return f"Record of {self.model.__name__} has no {self.field}"


@dataclass(eq=False)
class MissingRelatedError(DataError):
    """Source did not return a model referenced by a loaded record."""

    model: type
    key: str
    value: object

    def __str__(self) -> str:
        return (
            f"{self.model.__name__} with {self.key}={self.value!r} "
            "is not found"
        )


class IncompletePageError(DataError):
    """Pages of a selection cannot be read to the end."""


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
    NOT_PENDING = "accept() got a request which is not pending"
    LEVEL_NOT_ACCEPTED = (
        "requests of the next level are asked before all requests "
        "of the current level are accepted"
    )
    NOT_COMPLETE = "result() is called before all requests are accepted"
    COLLECTION_NOT_LOADED = "a collection is used before it is loaded"


@dataclass(eq=False)
class LoadingOrderError(OrmError, RuntimeError):
    """Methods of a loading session are called out of order.

    `subject` is the request or the collection key causing the problem.
    """

    problem: LoadingOrderProblem
    subject: object = None

    def __str__(self) -> str:
        if self.subject is None:
            return self.problem.value
        return f"{self.problem.value}: {self.subject}"


@dataclass(eq=False)
class UnmappedTypeError(OrmError, TypeError):
    type_: object

    def __str__(self) -> str:
        return f"{self.type_} is neither a mapped model nor a list of them"


@dataclass(eq=False)
class VariadicArgumentsError(OrmError, TypeError):
    argument: str

    def __str__(self) -> str:
        return f"*{self.argument} cannot be passed to a loader"


@dataclass(eq=False)
class AsyncMethodError(OrmError, TypeError):
    """Async client method is called by a sync session."""

    method: object

    def __str__(self) -> str:
        return f"{self.method} is async, use AsyncSession"


@dataclass(eq=False)
class SyncMethodError(OrmError, TypeError):
    """Sync client method is called by an async session.

    Sync methods created by `many` can be used by async sessions.
    """

    method: object

    def __str__(self) -> str:
        return f"{self.method} is sync, use Session"
