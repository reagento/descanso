"""Reading and writing data of models and responses.

Attributes are used for objects, items for mappings.
"""

from collections.abc import Mapping, MutableMapping, Sequence

from descanso.orm.core.errors import UnexpectedDataError

_MISSING = object()


def read(data: object, name: str) -> object:
    """Return the attribute or the item, check absence with `is_missing()`."""
    if isinstance(data, Mapping):
        return data.get(name, _MISSING)
    return getattr(data, name, _MISSING)


def is_missing(value: object) -> bool:
    return value is _MISSING


def write(data: object, name: str, value: object) -> None:
    """Set the attribute or the item."""
    if isinstance(data, MutableMapping):
        data[name] = value
    else:
        setattr(data, name, value)


def write_path(data: object, path: Sequence[str], value: object) -> None:
    """Set the value at the path, nothing is set if a step is missing."""
    *parents, name = path
    for step in parents:
        data = read(data, step)
        if data is None or is_missing(data):
            return
    write(data, name, value)


def as_sequence(value: object) -> Sequence[object]:
    """Return elements of an array, strings are not arrays."""
    if not isinstance(value, Sequence) or isinstance(value, str | bytes):
        raise UnexpectedDataError(list, value)
    return value
