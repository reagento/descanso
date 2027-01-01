"""Paths built by attribute access.

`field` starts at a response of a method, `local` and `remote` start at
models joined by a relationship.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from enum import Enum

from descanso.orm.core._access import as_sequence, is_missing, read
from descanso.orm.core._key import Key, key_name
from descanso.orm.core.errors import (
    CompositePathError,
    EachInPathError,
    KeyValueError,
    MissingFieldError,
    ResponsePathError,
    UnexpectedDataError,
    UnexpectedValueError,
)


class Side(Enum):
    LOCAL = "local"
    REMOTE = "remote"


class Each(Enum):
    """Step into every element of an array."""

    EACH = "each()"


@dataclass(frozen=True, slots=True)
class FieldPath:
    """Path inside a response of a method, such as ``field.data.users``.

    ``each()`` steps into every element of an array, it is allowed only in
    paths to keys of `select()`. Names `each`, `_steps` and dunder names
    are reserved.
    """

    _steps: tuple[str | Each, ...] = ()

    def __getattr__(self, name: str) -> "FieldPath":
        if name.startswith("__"):
            raise AttributeError(name)
        return FieldPath((*self._steps, name))

    def each(self) -> "FieldPath":
        return FieldPath((*self._steps, Each.EACH))

    def __iter__(self) -> Iterator[str | Each]:
        return iter(self._steps)

    def __repr__(self) -> str:
        return ".".join(("field", *map(step_name, self._steps)))


def step_name(step: str | Each) -> str:
    return step.value if isinstance(step, Each) else step


def plain_steps(path: FieldPath, owner: str) -> tuple[str, ...]:
    """Return names of the path without ``each()``, `owner` is for errors."""
    steps = tuple(step for step in path if isinstance(step, str))
    if len(steps) != len(tuple(path)):
        raise EachInPathError(owner, repr(path))
    return steps


def read_values(
    data: object,
    steps: tuple[str | Each, ...],
    owner: str,
) -> list[object]:
    """Return values at the path, the last value must be an array.

    `owner` is named in errors.
    """
    if Each.EACH not in steps:
        steps = (*steps, Each.EACH)
    current = [data]
    for step in steps:
        if step is Each.EACH:
            current = [
                item
                for value in current
                for item in each_item(value, steps, owner)
            ]
        else:
            current = [
                read_step(value, step, steps, owner) for value in current
            ]
    return current


def each_item(
    data: object,
    steps: tuple[str | Each, ...],
    owner: str,
) -> Sequence[object]:
    """Return elements of an array, `owner` is named in errors."""
    try:
        return as_sequence(data)
    except UnexpectedDataError as error:
        path = tuple(map(step_name, steps))
        raise UnexpectedValueError(owner, path, list, data) from error


def read_step(
    data: object,
    step: str,
    steps: tuple[str | Each, ...],
    owner: str,
) -> object:
    value = read(data, step)
    if is_missing(value):
        path = tuple(map(step_name, steps))
        raise ResponsePathError(owner, path, step)
    return value


@dataclass(frozen=True)
class PathRef:
    side: Side
    steps: tuple[str | Each, ...]

    def values(self, model: object) -> list[object]:
        """Collect non-null values located at the path inside the model."""
        current = [model]
        for step in self.steps:
            if step is Each.EACH:
                current = [
                    item for value in current for item in as_sequence(value)
                ]
            else:
                current = [self._read(model, value, step) for value in current]
            current = [value for value in current if value is not None]
        return current

    def _read(self, model: object, data: object, step: str) -> object:
        value = read(data, step)
        if is_missing(value):
            raise MissingFieldError(type(model), self.field_path())
        return value

    def field_path(self) -> str:
        """Return the path without the side, such as ``author.id``."""
        return ".".join(map(step_name, self.steps))

    def __str__(self) -> str:
        if not self.steps:
            return self.side.value
        return f"{self.side.value}.{self.field_path()}"


@dataclass(frozen=True)
class CompositeRef:
    """Fields of a model forming a composite key, such as ``remote["a", "b"]``.

    Its value is a tuple of values of the fields, there is no value if one
    of them is None.
    """

    side: Side
    names: tuple[str, ...]

    def values(self, model: object) -> list[object]:
        parts = [self._read(model, name) for name in self.names]
        if any(part is None for part in parts):
            return []
        return [key_value(parts, self.names)]

    def _read(self, model: object, name: str) -> object:
        value = read(model, name)
        if is_missing(value):
            raise MissingFieldError(type(model), name)
        return value

    def field_path(self) -> str:
        return key_name(self.names)

    def __str__(self) -> str:
        return f"{self.side.value}[{', '.join(map(repr, self.names))}]"


def key_value(value: object, key: Key) -> object:
    """Return a value of the key, a tuple for a composite key.

    A value of a composite key is any sequence of the size of the key,
    such as a list from JSON.
    """
    if not isinstance(key, tuple):
        return value
    if not isinstance(value, Sequence) or isinstance(value, str | bytes):
        raise KeyValueError(key, value)
    items = tuple(value)
    if len(items) != len(key) or not all(map(is_hashable, items)):
        raise KeyValueError(key, value)
    return items


def is_hashable(value: object) -> bool:
    try:
        hash(value)
    except TypeError:
        return False
    return True


@dataclass(frozen=True)
class TupleRef:
    """Values of a path used as values of a composite key.

    A value with a None item is skipped.
    """

    ref: PathRef
    key: tuple[str, ...]

    def values(self, model: object) -> list[object]:
        values = [key_value(item, self.key) for item in self.ref.values(model)]
        return [
            value for value in values
            if isinstance(value, tuple) and None not in value
        ]


# path of a relationship: a field path or fields of a composite key
KeyRef = PathRef | CompositeRef


@dataclass(frozen=True)
class JoinCondition:
    """Condition of a relationship before binding to mappers.

    `many` is set by `in_()`: the local path contains several keys.
    """

    local: KeyRef
    remote: KeyRef
    many: bool

    def __str__(self) -> str:
        if self.many:
            return f"{self.remote}.in_({self.local})"
        return f"{self.local} == {self.remote}"


@dataclass(frozen=True, eq=False, slots=True)
class RelationPath:
    """Path inside a model joined by a relationship.

    Attribute access extends the path, ``each()`` steps into every element
    of an array, ``local["a", "b"]`` and ``remote["a", "b"]`` are fields of
    a composite key. Names `each`, `in_`, `_ref` and dunder names are
    reserved.
    """

    _ref: KeyRef

    def __getattr__(self, name: str) -> "RelationPath":
        if name.startswith("__"):
            raise AttributeError(name)
        return RelationPath(PathRef(self._ref.side, (*steps(self._ref), name)))

    def __getitem__(self, names: Key) -> "RelationPath":
        """Return fields of a composite key, only at the root of a side.

        The key is checked by ``configure()``.
        """
        if steps(self._ref):
            raise CompositePathError(f"{self._ref}[{names!r}]")
        if not isinstance(names, tuple):
            names = (names,)
        return RelationPath(CompositeRef(self._ref.side, names))

    def each(self) -> "RelationPath":
        path = (*steps(self._ref), Each.EACH)
        return RelationPath(PathRef(self._ref.side, path))

    def in_(self, keys: "RelationPath") -> JoinCondition:
        """Match this remote key with any of local keys."""
        local = keys._ref  # noqa: SLF001
        if isinstance(local, PathRef) and Each.EACH not in local.steps:
            local = PathRef(local.side, (*local.steps, Each.EACH))
        return JoinCondition(local=local, remote=self._ref, many=True)

    def __eq__(self, other: object) -> JoinCondition:  # type: ignore[override]
        """Match this local value with a remote key."""
        if not isinstance(other, RelationPath):
            return NotImplemented
        return JoinCondition(local=self._ref, remote=other._ref, many=False)

    def __repr__(self) -> str:
        return str(self._ref)


def steps(ref: KeyRef) -> tuple[str | Each, ...]:
    """Return steps of a path, a composite key has no steps to extend."""
    if isinstance(ref, CompositeRef):
        raise CompositePathError(str(ref))
    return ref.steps


field = FieldPath()
local = RelationPath(PathRef(Side.LOCAL, ()))
remote = RelationPath(PathRef(Side.REMOTE, ()))
