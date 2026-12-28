"""Paths inside records built by attribute access.

`field` starts at the body of a response, `local` and `remote` start at
records of models joined by a relationship.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum

from descanso.orm.core._records import as_list, as_record


class Side(Enum):
    LOCAL = "local"
    REMOTE = "remote"


class Each(Enum):
    """Step into every element of an array."""

    EACH = "each()"


@dataclass(frozen=True, slots=True)
class FieldPath:
    """Path inside a decoded response body, such as ``field.data.users``.

    Names `_steps` and dunder names are reserved.
    """

    _steps: tuple[str, ...] = ()

    def __getattr__(self, name: str) -> "FieldPath":
        if name.startswith("__"):
            raise AttributeError(name)
        return FieldPath((*self._steps, name))

    def __iter__(self) -> Iterator[str]:
        return iter(self._steps)

    def __repr__(self) -> str:
        return ".".join(("field", *self._steps))


@dataclass(frozen=True)
class PathRef:
    side: Side
    steps: tuple[str | Each, ...]

    def values(self, record: object) -> list[object]:
        """Collect non-null values located at the path inside the record."""
        current = [record]
        for step in self.steps:
            if step is Each.EACH:
                current = [
                    item for value in current for item in as_list(value)
                ]
            else:
                current = [as_record(value)[step] for value in current]
            current = [value for value in current if value is not None]
        return current

    def field_path(self) -> str:
        """Return the path without the side, such as ``author.id``."""
        return ".".join(
            step.value if isinstance(step, Each) else step
            for step in self.steps
        )

    def __str__(self) -> str:
        if not self.steps:
            return self.side.value
        return f"{self.side.value}.{self.field_path()}"


@dataclass(frozen=True)
class JoinCondition:
    """Condition of a relationship before binding to mappers.

    `many` is set by `in_()`: the local path contains several keys.
    """

    local: PathRef
    remote: PathRef
    many: bool

    def __str__(self) -> str:
        if self.many:
            return f"{self.remote}.in_({self.local})"
        return f"{self.local} == {self.remote}"


@dataclass(frozen=True, eq=False, slots=True)
class RelationPath:
    """Path inside a record of a model joined by a relationship.

    Attribute access extends the path, ``each()`` steps into every element
    of an array. Names `each`, `in_`, `_ref` and dunder names are reserved.
    """

    _ref: PathRef

    def __getattr__(self, name: str) -> "RelationPath":
        if name.startswith("__"):
            raise AttributeError(name)
        return RelationPath(PathRef(self._ref.side, (*self._ref.steps, name)))

    def each(self) -> "RelationPath":
        steps = (*self._ref.steps, Each.EACH)
        return RelationPath(PathRef(self._ref.side, steps))

    def in_(self, keys: "RelationPath") -> JoinCondition:
        """Match this remote key with any of local keys."""
        local = keys._ref  # noqa: SLF001
        if Each.EACH not in local.steps:
            local = PathRef(local.side, (*local.steps, Each.EACH))
        return JoinCondition(local=local, remote=self._ref, many=True)

    def __eq__(self, other: object) -> JoinCondition:  # type: ignore[override]
        """Match this local value with a remote key."""
        if not isinstance(other, RelationPath):
            return NotImplemented
        return JoinCondition(local=self._ref, remote=other._ref, many=False)

    def __repr__(self) -> str:
        return str(self._ref)


field = FieldPath()
local = RelationPath(PathRef(Side.LOCAL, ()))
remote = RelationPath(PathRef(Side.REMOTE, ()))
