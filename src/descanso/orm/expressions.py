from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum

from .raw import as_list, as_object


class PathStep(Enum):
    EACH = "each"


PathItem = str | PathStep


@dataclass(frozen=True)
class ColumnRef:
    owner: type
    path: tuple[PathItem, ...]

    def values(self, raw: object) -> list[object]:
        """Collect non-null values located at the path inside raw data."""
        current = [raw]
        for step in self.path:
            if step is PathStep.EACH:
                current = [
                    item for value in current for item in as_list(value)
                ]
            else:
                current = [as_object(value)[step] for value in current]
            current = [value for value in current if value is not None]
        return current

    def __str__(self) -> str:
        steps = (
            "each()" if step is PathStep.EACH else step for step in self.path
        )
        return ".".join((self.owner.__name__, *steps))


@dataclass(frozen=True)
class JoinCondition:
    """Relationship condition: `local` belongs to the parent model,
    `remote` names the loader key of the related model.
    """

    local: ColumnRef
    remote: ColumnRef
    collection: bool


class Column:
    """Path to a value inside raw response data of a mapped model.

    Attribute access extends the path, so any field of the source response
    can be referenced, including fields which are absent in the model.
    Use ``each()`` to step into every element of an array.
    """

    __slots__ = ("_ref",)
    __hash__ = None  # type: ignore[assignment]

    def __init__(self, owner: type, path: Sequence[PathItem] = ()) -> None:
        self._ref = ColumnRef(owner, tuple(path))

    def __getattr__(self, name: str) -> "Column":
        if name.startswith("_"):
            raise AttributeError(name)
        return self._extend(name)

    def each(self) -> "Column":
        return self._extend(PathStep.EACH)

    def in_(self, other: "Column") -> JoinCondition:
        """Match keys of this model with an array of keys of `other`."""
        local = other._ref  # noqa: SLF001
        if PathStep.EACH not in local.path:
            local = ColumnRef(local.owner, (*local.path, PathStep.EACH))
        return JoinCondition(local=local, remote=self._ref, collection=True)

    def __eq__(self, other: object) -> JoinCondition:  # type: ignore[override]
        """Match a key of this model with a key of `other` model."""
        if not isinstance(other, Column):
            return NotImplemented
        return JoinCondition(
            local=self._ref,
            remote=other._ref,
            collection=False,
        )

    def __repr__(self) -> str:
        return f"Column({self._ref})"

    def _extend(self, step: PathItem) -> "Column":
        return Column(self._ref.owner, (*self._ref.path, step))
