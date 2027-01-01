"""Passing values of a key to an argument of a method."""

from collections.abc import Sequence
from dataclasses import dataclass

from descanso.orm.core.errors import NonPositiveLimitError


@dataclass(frozen=True)
class KeyArgument:
    """Argument receiving values of a key, created by `batch()`/`single()`.

    `size` limits the number of values per call, `single` passes one value
    instead of a list.
    """

    name: str
    size: int | None = None
    single: bool = False

    def __post_init__(self) -> None:
        if self.size is not None and (
            not isinstance(self.size, int) or self.size <= 0
        ):
            raise NonPositiveLimitError("size", self.size)

    def chunks(self, values: Sequence[object]) -> list[list[object]]:
        """Split unique values into values of separate calls."""
        unique = list(dict.fromkeys(values))
        step = 1 if self.single else self.size or max(len(unique), 1)
        return [
            unique[start:start + step]
            for start in range(0, len(unique), step)
        ]

    def value(self, chunk: Sequence[object]) -> object:
        """Return the value of the argument for values of one call."""
        return chunk[0] if self.single else list(chunk)


def batch(name: str, size: int | None = None) -> KeyArgument:
    """Pass values as lists, at most `size` values per call.

    By default all values are passed in one list in order of appearance.
    """
    return KeyArgument(name, size)


def single(name: str) -> KeyArgument:
    """Pass every value in a separate call."""
    return KeyArgument(name, single=True)


def key_argument(value: "str | KeyArgument") -> KeyArgument:
    """Return the argument, a string is a name for `batch()`."""
    return batch(value) if isinstance(value, str) else value
